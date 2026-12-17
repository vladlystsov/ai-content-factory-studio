from __future__ import annotations

import logging
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.google import OAuthError
from app.config import Settings
from app.contracts import ProjectManifest, ProjectSettings, ProjectStatus
from app.db.models import Project, User, Workspace
from app.drive.client import DriveClient, DriveError
from app.drive.service import DriveNotConnected, DriveReauthRequired, DriveService
from app.projects.slugs import ensure_unique_slug, make_slug, normalize_explicit_slug
from app.utils.time import iso_utc, utcnow, utcnow_iso

logger = logging.getLogger(__name__)

MANIFEST_NAME = "project.json"
MANIFEST_BAK_NAME = "project.json.bak"
MANIFEST_MIME = "application/json"
PROJECT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class ProjectNotFound(LookupError):
    pass


class ProjectValidationError(ValueError):
    pass


class ProjectCorruptError(RuntimeError):
    pass


@dataclass(frozen=True)
class SyncOutcome:
    status: str  # synced | conflict | error | local
    action: str  # created | pushed | pulled | unchanged | conflict_* | none | error
    message: str | None = None
    conflict_file: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "action": self.action,
            "message": self.message,
            "conflict_file": self.conflict_file,
        }


def manifest_bytes(manifest: ProjectManifest) -> bytes:
    return (manifest.model_dump_json(indent=2) + "\n").encode("utf-8")


def read_manifest(project_dir: Path) -> ProjectManifest:
    path = project_dir / MANIFEST_NAME
    if not path.is_file():
        raise ProjectCorruptError(f"{MANIFEST_NAME} не найден в папке проекта")
    try:
        return ProjectManifest.model_validate_json(path.read_bytes())
    except ValidationError as exc:
        raise ProjectCorruptError(f"{MANIFEST_NAME} повреждён: {exc.errors()[0].get('msg', 'validation error')}") from exc


def write_manifest(project_dir: Path, manifest: ProjectManifest, *, backup: bool = True) -> None:
    target = project_dir / MANIFEST_NAME
    if backup and target.is_file():
        shutil.copy2(target, project_dir / MANIFEST_BAK_NAME)
    tmp = project_dir / f"{MANIFEST_NAME}.tmp"
    tmp.write_bytes(manifest_bytes(manifest))
    os.replace(tmp, target)


def directory_size(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for child in path.rglob("*"):
        try:
            if child.is_file():
                total += child.stat().st_size
        except OSError:
            continue
    return total


def _remote_bytes(remote_files: list[dict[str, Any]] | None) -> int:
    return sum(
        int(item.get("size") or 0)
        for item in (remote_files or [])
        if not item.get("is_folder")
    )


def project_summary(project: Project, *, local_bytes: int) -> dict[str, Any]:
    remote_files = project.remote_files_json or []
    return {
        "id": project.id,
        "name": project.name,
        "slug": project.slug,
        "status": project.status,
        "revision": project.manifest_revision,
        "synced_revision": project.synced_revision,
        "sync_status": project.sync_status,
        "last_sync_error": project.last_sync_error,
        "last_synced_at": iso_utc(project.last_synced_at) if project.last_synced_at else None,
        "created_at": iso_utc(project.created_at),
        "updated_at": iso_utc(project.updated_at),
        "drive_folder_id": project.drive_folder_id,
        "local_bytes": local_bytes,
        "remote_files_count": sum(1 for item in remote_files if not item.get("is_folder")),
    }


def project_detail(
    project: Project,
    manifest: ProjectManifest,
    *,
    user_id: str,
    local_bytes: int,
) -> dict[str, Any]:
    remote_files = project.remote_files_json or []
    return {
        "project": project_summary(project, local_bytes=local_bytes),
        "manifest": manifest.model_dump(mode="json"),
        "local_dir": f"{user_id}/projects/{project.id}",
        "remote_files": remote_files,
        "storage": {
            "local_bytes": local_bytes,
            "drive_bytes": _remote_bytes(remote_files),
        },
    }


class ProjectService:
    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        device_id: str,
        drive: DriveService,
    ) -> None:
        self.db = db
        self.settings = settings
        self.device_id = device_id
        self.drive = drive

    # ------------------------------------------------------------------ paths
    def project_dir(self, user_id: str, project_id: str) -> Path:
        if not PROJECT_ID_PATTERN.match(project_id):
            raise ProjectValidationError("invalid project id")
        return self.settings.workspace_root / user_id / "projects" / project_id

    def _folder_name(self, slug: str, project_id: str) -> str:
        return f"{slug}__{project_id}"

    def _existing_slugs(self, workspace_id: str) -> set[str]:
        rows = self.db.scalars(
            select(Project.slug).where(Project.workspace_id == workspace_id)
        )
        return set(rows)

    def local_bytes(self, user_id: str, project_id: str) -> int:
        return directory_size(self.project_dir(user_id, project_id))

    # ------------------------------------------------------------------ queries
    def list_projects(self, workspace: Workspace) -> list[Project]:
        return list(
            self.db.scalars(
                select(Project)
                .where(Project.workspace_id == workspace.id, Project.deleted_at.is_(None))
                .order_by(Project.updated_at.desc(), Project.created_at.desc())
            )
        )

    def get_project(self, workspace: Workspace, project_id: str) -> Project:
        project = self.db.scalar(
            select(Project).where(
                Project.id == project_id,
                Project.workspace_id == workspace.id,
                Project.deleted_at.is_(None),
            )
        )
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def summary_items(self, user: User, workspace: Workspace) -> list[dict[str, Any]]:
        return [
            project_summary(project, local_bytes=self.local_bytes(user.id, project.id))
            for project in self.list_projects(workspace)
        ]

    def project_detail_payload(self, user: User, project: Project) -> dict[str, Any]:
        manifest = read_manifest(self.project_dir(user.id, project.id))
        return project_detail(
            project,
            manifest,
            user_id=user.id,
            local_bytes=self.local_bytes(user.id, project.id),
        )

    # ------------------------------------------------------------------ mutations
    def create_project(
        self,
        *,
        user: User,
        workspace: Workspace,
        name: str,
        slug: str | None = None,
        settings: ProjectSettings | None = None,
    ) -> tuple[Project, SyncOutcome]:
        clean_name = _validate_name(name)
        existing = self._existing_slugs(workspace.id)
        try:
            clean_slug = (
                normalize_explicit_slug(slug, existing) if slug else make_slug(clean_name, existing)
            )
        except ValueError as exc:
            raise ProjectValidationError(str(exc)) from exc

        project_settings = settings or ProjectSettings()
        project_id = _new_uuid()
        project_dir = self.project_dir(user.id, project_id)
        project_dir.mkdir(parents=True, exist_ok=True)

        manifest = ProjectManifest(
            project_id=project_id,
            name=clean_name,
            slug=clean_slug,
            revision=1,
            device_id=self.device_id,
            updated_at=utcnow_iso(),
            status=ProjectStatus.DRAFT,
            settings=project_settings,
        )
        write_manifest(project_dir, manifest, backup=False)

        project = Project(
            id=project_id,
            workspace_id=workspace.id,
            name=clean_name,
            slug=clean_slug,
            manifest_revision=manifest.revision,
            synced_revision=0,
            status=manifest.status.value,
            settings_json=manifest.settings.model_dump(mode="json"),
            sync_status="local",
            remote_files_json=[],
        )
        self.db.add(project)
        self.db.commit()
        logger.info("project created id=%s slug=%s", project.id, project.slug)

        outcome = self.sync_project(user=user, workspace=workspace, project=project)
        return project, outcome

    def update_project(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        name: str | None = None,
        settings_fields: dict[str, Any] | None = None,
    ) -> tuple[SyncOutcome | None, ProjectManifest]:
        project_dir = self.project_dir(user.id, project.id)
        manifest = read_manifest(project_dir)
        changed = False

        if name is not None:
            clean_name = _validate_name(name)
            if clean_name != manifest.name:
                manifest.name = clean_name
                changed = True

        if settings_fields:
            current = manifest.settings.model_dump(mode="json")
            for key, value in settings_fields.items():
                if key == "resolution" and value is not None:
                    current[key] = list(value)
                else:
                    current[key] = value
            try:
                new_settings = ProjectSettings.model_validate(current)
            except ValidationError as exc:
                raise ProjectValidationError(str(exc.errors()[0].get("msg", "invalid settings"))) from exc
            if new_settings != manifest.settings:
                manifest.settings = new_settings
                changed = True

        if not changed:
            return None, manifest

        manifest.revision = manifest.revision + 1
        manifest.updated_at = utcnow_iso()
        manifest.device_id = self.device_id
        write_manifest(project_dir, manifest, backup=True)
        self._apply_manifest_to_project(project, manifest)
        self.db.commit()
        outcome = self.sync_project(user=user, workspace=workspace, project=project)
        return outcome, manifest

    def mutate_manifest(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        mutate: Callable[[ProjectManifest], bool],
        sync: bool = True,
    ) -> tuple[SyncOutcome | None, ProjectManifest]:
        """Apply a change to `project.json`, bump revision and optionally sync to Drive.

        `mutate` returns True when the manifest changed.
        """
        project_dir = self.project_dir(user.id, project.id)
        manifest = read_manifest(project_dir)
        changed = mutate(manifest)
        if not changed:
            return None, manifest
        manifest.revision = manifest.revision + 1
        manifest.updated_at = utcnow_iso()
        manifest.device_id = self.device_id
        write_manifest(project_dir, manifest, backup=True)
        self._apply_manifest_to_project(project, manifest)
        self.db.commit()
        outcome = (
            self.sync_project(user=user, workspace=workspace, project=project) if sync else None
        )
        return outcome, manifest

    def delete_project(self, workspace: Workspace, project_id: str) -> None:
        project = self.get_project(workspace, project_id)
        project.deleted_at = utcnow()
        self.db.commit()
        # Local files and the Drive folder are intentionally kept (no silent data loss).

    # ------------------------------------------------------------------ sync
    def sync_project(self, *, user: User, workspace: Workspace, project: Project) -> SyncOutcome:
        if not self.drive.has_drive(user.id):
            if self.drive.needs_reauth(user.id):
                return self._record_error(
                    project, "Требуется повторный вход через Google", status="error"
                )
            if project.drive_folder_id is None:
                project.sync_status = "local"
                project.last_sync_error = None
                self.db.commit()
            return SyncOutcome(status="local", action="none")
        try:
            with self.drive.client(user) as client:
                return self._sync_with_client(user=user, workspace=workspace, project=project, client=client)
        except DriveReauthRequired as exc:
            return self._record_error(project, str(exc), status="error")
        except DriveNotConnected:
            project.sync_status = "local"
            self.db.commit()
            return SyncOutcome(status="local", action="none")
        except (DriveError, OAuthError, httpx.HTTPError, ProjectCorruptError) as exc:
            message = _sync_error_message(exc)
            logger.warning("project sync failed id=%s: %s", project.id, message)
            return self._record_error(project, message, status="error")

    def _record_error(self, project: Project, message: str, *, status: str) -> SyncOutcome:
        project.sync_status = status
        project.last_sync_error = message[:500]
        self.db.commit()
        return SyncOutcome(status=status, action="error", message=project.last_sync_error)

    def _sync_with_client(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        client: DriveClient,
    ) -> SyncOutcome:
        project_dir = self.project_dir(user.id, project.id)
        local = read_manifest(project_dir)
        root_id = self._ensure_root(workspace, client)

        created_folder = False
        folder_id = project.drive_folder_id
        if not folder_id:
            folder_name = self._folder_name(project.slug, project.id)
            existing_folder = client.find_folder(root_id, folder_name)
            if existing_folder is not None:
                folder_id = existing_folder.id
            else:
                folder_id = client.create_folder(folder_name, root_id).id
                created_folder = True
            project.drive_folder_id = folder_id

        remote_meta = client.find_child(folder_id, MANIFEST_NAME)
        action = "unchanged"
        status = "synced"
        conflict_file: str | None = None
        winner = local
        synced_revision = local.revision

        if remote_meta is None:
            uploaded = client.upload_file(
                folder_id, MANIFEST_NAME, manifest_bytes(local), MANIFEST_MIME
            )
            project.manifest_drive_file_id = uploaded.id
            action = "created" if created_folder else "pushed"
            synced_revision = local.revision
        else:
            project.manifest_drive_file_id = remote_meta.id
            remote_bytes = client.download_file(remote_meta.id)
            try:
                remote = ProjectManifest.model_validate_json(remote_bytes)
            except ValidationError as exc:
                raise DriveError(None, "удалённый project.json не прошёл валидацию") from exc
            if remote.project_id != project.id:
                raise DriveError(None, "project.json в папке принадлежит другому проекту")

            synced = project.synced_revision
            same = local.model_dump(mode="json") == remote.model_dump(mode="json")
            local_changed = local.revision > synced
            remote_changed = remote.revision > synced

            if same:
                winner = local
                synced_revision = local.revision
            elif remote.revision == local.revision or (local_changed and remote_changed):
                conflict = self._resolve_conflict(
                    project_dir=project_dir,
                    local=local,
                    remote=remote,
                    remote_bytes=remote_bytes,
                    client=client,
                    folder_id=folder_id,
                    project=project,
                )
                winner, action, conflict_file = conflict.winner, conflict.action, conflict.conflict_file
                status = "conflict"
                synced_revision = winner.revision
            elif local_changed and not remote_changed:
                self._push_manifest(client, folder_id, project, local)
                winner, action, synced_revision = local, "pushed", local.revision
            elif remote_changed and not local_changed:
                write_manifest(project_dir, remote, backup=True)
                winner, action, synced_revision = remote, "pulled", remote.revision
            elif (remote.revision, remote.updated_at) > (local.revision, local.updated_at):
                # No tracked base (e.g. imported DB row): newer manifest wins.
                write_manifest(project_dir, remote, backup=True)
                winner, action, synced_revision = remote, "pulled", remote.revision
            else:
                self._push_manifest(client, folder_id, project, local)
                winner, action, synced_revision = local, "pushed", local.revision

        self._apply_manifest_to_project(project, winner)
        project.synced_revision = synced_revision
        project.last_synced_at = utcnow()
        project.sync_status = status
        project.last_sync_error = None
        remote_files = client.list_folder(folder_id)
        project.remote_files_json = [item.to_dict() for item in remote_files]
        self.db.commit()
        return SyncOutcome(
            status=status, action=action, conflict_file=conflict_file
        )

    def _push_manifest(
        self, client: DriveClient, folder_id: str, project: Project, manifest: ProjectManifest
    ) -> None:
        uploaded = client.upload_file(
            folder_id,
            MANIFEST_NAME,
            manifest_bytes(manifest),
            MANIFEST_MIME,
            file_id=project.manifest_drive_file_id,
        )
        project.manifest_drive_file_id = uploaded.id

    def _resolve_conflict(
        self,
        *,
        project_dir: Path,
        local: ProjectManifest,
        remote: ProjectManifest,
        remote_bytes: bytes,
        client: DriveClient,
        folder_id: str,
        project: Project,
    ) -> _ConflictResolution:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        conflict_name = f"project.conflict.{stamp}.json"
        suffix = 2
        while (project_dir / conflict_name).exists() or any(
            item.get("name") == conflict_name for item in (project.remote_files_json or [])
        ):
            conflict_name = f"project.conflict.{stamp}-{suffix}.json"
            suffix += 1

        if (remote.revision, remote.updated_at) >= (local.revision, local.updated_at):
            conflict_bytes = manifest_bytes(local)
            (project_dir / conflict_name).write_bytes(conflict_bytes)
            write_manifest(project_dir, remote, backup=True)
            winner, action = remote, "conflict_remote"
        else:
            conflict_bytes = remote_bytes
            (project_dir / conflict_name).write_bytes(conflict_bytes)
            self._push_manifest(client, folder_id, project, local)
            winner, action = local, "conflict_local"

        client.upload_file(folder_id, conflict_name, conflict_bytes, MANIFEST_MIME)
        return _ConflictResolution(winner=winner, action=action, conflict_file=conflict_name)

    def _ensure_root(self, workspace: Workspace, client: DriveClient) -> str:
        if workspace.drive_root_id:
            return workspace.drive_root_id
        name = self.settings.drive_root_folder
        existing = client.find_folder("root", name)
        folder = existing if existing is not None else client.create_folder(name, "root")
        workspace.drive_root_id = folder.id
        self.db.flush()
        return folder.id

    def _apply_manifest_to_project(self, project: Project, manifest: ProjectManifest) -> None:
        project.name = manifest.name
        project.slug = manifest.slug
        project.manifest_revision = manifest.revision
        project.status = manifest.status.value
        project.settings_json = manifest.settings.model_dump(mode="json")

    # ------------------------------------------------------------------ Drive discovery / changes
    def discover_projects(self, *, user: User, workspace: Workspace) -> list[Project]:
        if not self.drive.has_drive(user.id):
            raise DriveNotConnected("Google Drive не подключён")
        created: list[Project] = []
        with self.drive.client(user) as client:
            root_id = self._ensure_root(workspace, client)
            folders = [item for item in client.list_folder(root_id) if item.is_folder]
            existing_ids = set(
                self.db.scalars(select(Project.id).where(Project.workspace_id == workspace.id))
            )
            existing_folders = set(
                self.db.scalars(
                    select(Project.drive_folder_id).where(
                        Project.workspace_id == workspace.id,
                        Project.drive_folder_id.is_not(None),
                    )
                )
            )
            for folder in folders:
                if folder.id in existing_folders:
                    continue
                meta = client.find_child(folder.id, MANIFEST_NAME)
                if meta is None:
                    continue
                try:
                    manifest = ProjectManifest.model_validate_json(client.download_file(meta.id))
                except (ValidationError, DriveError) as exc:
                    logger.warning("skip Drive folder %s: invalid project.json (%s)", folder.name, exc)
                    continue
                if not PROJECT_ID_PATTERN.match(manifest.project_id):
                    logger.warning("skip Drive folder %s: invalid project_id", folder.name)
                    continue
                if manifest.project_id in existing_ids:
                    existing_project = self.db.get(Project, manifest.project_id)
                    if (
                        existing_project is not None
                        and existing_project.workspace_id == workspace.id
                        and not existing_project.drive_folder_id
                    ):
                        existing_project.drive_folder_id = folder.id
                        existing_project.manifest_drive_file_id = meta.id
                        existing_folders.add(folder.id)
                    continue

                slug = manifest.slug
                existing_slugs = self._existing_slugs(workspace.id)
                if slug in existing_slugs:
                    slug = ensure_unique_slug(slug, existing_slugs)
                project_manifest = (
                    manifest.model_copy(update={"slug": slug}) if slug != manifest.slug else manifest
                )
                project_dir = self.project_dir(user.id, project_manifest.project_id)
                project_dir.mkdir(parents=True, exist_ok=True)
                write_manifest(project_dir, project_manifest, backup=False)

                remote_files = client.list_folder(folder.id)
                project = Project(
                    id=project_manifest.project_id,
                    workspace_id=workspace.id,
                    name=project_manifest.name,
                    slug=project_manifest.slug,
                    drive_folder_id=folder.id,
                    manifest_drive_file_id=meta.id,
                    manifest_revision=project_manifest.revision,
                    synced_revision=project_manifest.revision,
                    status=project_manifest.status.value,
                    settings_json=project_manifest.settings.model_dump(mode="json"),
                    sync_status="synced",
                    last_synced_at=utcnow(),
                    remote_files_json=[item.to_dict() for item in remote_files],
                )
                self.db.add(project)
                self.db.flush()
                existing_ids.add(project.id)
                existing_folders.add(folder.id)
                created.append(project)
            self.db.commit()
        return created

    def refresh_from_drive(self, *, user: User, workspace: Workspace) -> dict[str, Any]:
        discovered = self.discover_projects(user=user, workspace=workspace)
        changes = self.poll_changes(user=user, workspace=workspace)
        return {
            "discovered": [
                project_summary(project, local_bytes=self.local_bytes(user.id, project.id))
                for project in discovered
            ],
            "changes": changes,
        }

    def poll_changes(self, *, user: User, workspace: Workspace) -> dict[str, Any]:
        if not self.drive.has_drive(user.id):
            raise DriveNotConnected("Google Drive не подключён")
        with self.drive.client(user) as client:
            token = workspace.drive_changes_page_token
            if not token:
                token = client.get_start_page_token()
                workspace.drive_changes_page_token = token
                self.db.commit()
                return {"initialized": True, "reset": False, "changes": [], "new_token": token}
            try:
                page = client.list_changes(token)
            except DriveError as exc:
                if exc.status_code == 410:
                    token = client.get_start_page_token()
                    workspace.drive_changes_page_token = token
                    self.db.commit()
                    return {"initialized": False, "reset": True, "changes": [], "new_token": token}
                raise
            workspace.drive_changes_page_token = page.new_token
            self.db.commit()
            return {
                "initialized": False,
                "reset": False,
                "changes": [change.to_dict() for change in page.changes],
                "new_token": page.new_token,
            }

    # ------------------------------------------------------------------ storage
    def storage_overview(self, *, user: User, workspace: Workspace) -> dict[str, Any]:
        projects = self.list_projects(workspace)
        project_items: list[dict[str, Any]] = []
        projects_bytes = 0
        for project in projects:
            local = self.local_bytes(user.id, project.id)
            projects_bytes += local
            remote_files = project.remote_files_json or []
            project_items.append(
                {
                    "id": project.id,
                    "name": project.name,
                    "local_bytes": local,
                    "drive_bytes": _remote_bytes(remote_files),
                    "remote_files_count": sum(
                        1 for item in remote_files if not item.get("is_folder")
                    ),
                }
            )
        cache_bytes = directory_size(self.settings.workspace_root / "cache")
        total_bytes = directory_size(self.settings.workspace_root)

        drive_info: dict[str, Any] = {
            "connected": False,
            "scope_mode": self.settings.drive_scope,
            "reauth_required": self.drive.needs_reauth(user.id),
            "quota_bytes": None,
            "usage_bytes": None,
            "usage_in_drive_bytes": None,
            "available_bytes": None,
            "error": None,
        }
        if self.drive.has_drive(user.id):
            try:
                with self.drive.client(user) as client:
                    quota = client.get_about()
                drive_info.update(
                    {
                        "connected": True,
                        "reauth_required": False,
                        **quota.to_dict(),
                    }
                )
            except DriveReauthRequired as exc:
                drive_info.update({"connected": False, "reauth_required": True, "error": str(exc)})
            except (DriveError, OAuthError, httpx.HTTPError) as exc:
                drive_info.update({"connected": True, "error": _sync_error_message(exc)})

        return {
            "drive": drive_info,
            "local": {
                "projects_bytes": projects_bytes,
                "cache_bytes": cache_bytes,
                "total_bytes": total_bytes,
            },
            "projects": project_items,
        }

    def project_storage(self, *, user: User, project: Project) -> dict[str, Any]:
        remote_files = project.remote_files_json or []
        local_bytes = self.local_bytes(user.id, project.id)
        return {
            "project_id": project.id,
            "local_bytes": local_bytes,
            "drive_bytes": _remote_bytes(remote_files),
            "remote_files": remote_files,
        }


@dataclass(frozen=True)
class _ConflictResolution:
    winner: ProjectManifest
    action: str
    conflict_file: str


def _validate_name(name: str) -> str:
    clean = name.strip()
    if not clean:
        raise ProjectValidationError("Название проекта не может быть пустым")
    if len(clean) > 120:
        raise ProjectValidationError("Название проекта слишком длинное (максимум 120 символов)")
    return clean


def _new_uuid() -> str:
    import uuid

    return str(uuid.uuid4())


def _sync_error_message(exc: BaseException) -> str:
    if isinstance(exc, DriveError) and exc.message:
        return exc.message[:500]
    text = str(exc).strip() or type(exc).__name__
    return text[:500]
