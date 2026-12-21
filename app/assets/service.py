from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import os
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.contracts import AssetKind, AssetRef, AssetRole, AssetStatus, ProjectManifest
from app.db.models import Asset, Project, Track, User, Workspace
from app.media.probe import probe_media
from app.projects.service import ProjectService, SyncOutcome, read_manifest
from app.utils.time import iso_utc

KIND_FOLDERS: dict[str, str] = {
    AssetKind.AUDIO: "audio",
    AssetKind.VIDEO: "video_pool",
    AssetKind.IMAGE: "images",
    AssetKind.FONT: "fonts",
    AssetKind.RENDER: "renders",
}

EXTENSION_MIME: dict[str, tuple[str, str]] = {
    ".mp3": ("audio", "audio/mpeg"),
    ".wav": ("audio", "audio/wav"),
    ".flac": ("audio", "audio/flac"),
    ".m4a": ("audio", "audio/mp4"),
    ".aac": ("audio", "audio/aac"),
    ".ogg": ("audio", "audio/ogg"),
    ".mp4": ("video", "video/mp4"),
    ".mov": ("video", "video/quicktime"),
    ".mkv": ("video", "video/x-matroska"),
    ".webm": ("video", "video/webm"),
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".webp": ("image", "image/webp"),
    ".ttf": ("font", "font/ttf"),
    ".otf": ("font", "font/otf"),
    ".woff": ("font", "font/woff"),
    ".woff2": ("font", "font/woff2"),
}

CHUNK_SIZE = 1024 * 1024
_UNSAFE_CHARS = re.compile(r"[^\w.\-()\[\] ]+")


class AssetNotFound(LookupError):
    pass


class AssetValidationError(ValueError):
    pass


@dataclass(frozen=True)
class UploadResult:
    asset: Asset
    deduped: bool
    manifest: ProjectManifest
    sync: SyncOutcome | None


def sanitize_filename(name: str) -> str:
    base = (name or "").replace("\\", "/").split("/")[-1].strip()
    base = base.replace("\x00", "")
    base = _UNSAFE_CHARS.sub("_", base)
    base = re.sub(r"\s+", " ", base).strip(" .")
    if not base:
        base = "file"
    stem, dot, suffix = base.rpartition(".")
    if not dot:
        return base[:120]
    suffix = suffix[:12]
    stem = stem[: max(1, 120 - len(suffix) - 1)]
    return f"{stem}.{suffix}"


def infer_kind_and_mime(
    filename: str, *, kind: str | None = None, content_type: str | None = None
) -> tuple[str, str]:
    suffix = Path(filename).suffix.lower()
    entry = EXTENSION_MIME.get(suffix)
    if entry is None:
        raise AssetValidationError(
            f"Неподдерживаемый формат файла: {suffix or 'без расширения'}"
        )
    inferred_kind, mapped_mime = entry
    resolved_kind = (kind or inferred_kind).strip().lower()
    try:
        AssetKind(resolved_kind)
    except ValueError as exc:
        raise AssetValidationError(f"Неизвестный тип ассета: {resolved_kind}") from exc
    if resolved_kind != inferred_kind:
        raise AssetValidationError(
            f"Расширение {suffix} не соответствует типу «{resolved_kind}» (ожидается {inferred_kind})"
        )
    mime = mapped_mime
    if content_type:
        clean_type = content_type.split(";")[0].strip().lower()
        known_font_mime = clean_type in (
            "application/octet-stream",
            "font/ttf",
            "font/otf",
            "font/woff",
            "font/woff2",
        )
        if (clean_type.startswith(f"{inferred_kind}/") or known_font_mime) and (
            clean_type != "application/octet-stream"
        ):
            mime = clean_type
    return resolved_kind, mime


def asset_project_rel_path(user_id: str, project_id: str, local_path: str) -> str:
    prefix = f"{user_id}/projects/{project_id}/"
    normalized = local_path.replace("\\", "/")
    if normalized.startswith(prefix):
        return normalized[len(prefix) :]
    return normalized


def asset_ref(asset: Asset, *, user_id: str, project_id: str) -> AssetRef:
    meta = dict(asset.meta_json or {})
    meta.pop("project_path", None)
    return AssetRef(
        id=asset.id,
        kind=AssetKind(asset.kind),
        role=AssetRole(asset.role),
        path=asset_project_rel_path(user_id, project_id, asset.local_path),
        sha256=asset.sha256,
        size_bytes=asset.size_bytes,
        mime=asset.mime or None,
        drive_file_id=asset.drive_file_id,
        duration_sec=asset.duration_sec,
        width=asset.width,
        height=asset.height,
        fps=asset.fps,
        status=AssetStatus(asset.status),
        meta=meta,
    )


def asset_dict(asset: Asset, *, user_id: str, project_id: str) -> dict:
    return {
        "id": asset.id,
        "project_id": asset.project_id,
        "kind": asset.kind,
        "role": asset.role,
        "original_name": asset.original_name,
        "path": asset_project_rel_path(user_id, project_id, asset.local_path),
        "local_path": asset.local_path,
        "sha256": asset.sha256,
        "size_bytes": asset.size_bytes,
        "mime": asset.mime,
        "duration_sec": asset.duration_sec,
        "width": asset.width,
        "height": asset.height,
        "fps": asset.fps,
        "status": asset.status,
        "meta": asset.meta_json or {},
        "drive_file_id": asset.drive_file_id,
        "created_at": iso_utc(asset.created_at),
        "updated_at": iso_utc(asset.updated_at),
    }


class AssetService:
    def __init__(self, *, db: Session, settings: Settings, projects: ProjectService) -> None:
        self.db = db
        self.settings = settings
        self.projects = projects

    # ------------------------------------------------------------------ helpers
    def project_dir(self, user_id: str, project_id: str) -> Path:
        return self.projects.project_dir(user_id, project_id)

    def cache_dir(self) -> Path:
        return self.settings.workspace_root / "cache"

    def cache_path(self, sha256: str) -> Path:
        return self.cache_dir() / sha256

    def resolve_asset_path(self, asset: Asset) -> Path:
        return self.settings.workspace_root / asset.local_path

    def resolve_existing_path(self, asset: Asset) -> Path | None:
        """Return the on-disk file for `asset`, falling back to the sha256 cache."""
        primary = self.resolve_asset_path(asset)
        if primary.is_file():
            return primary
        if asset.sha256:
            cached = self.cache_path(asset.sha256)
            if cached.is_file():
                return cached
        return None

    # ------------------------------------------------------------------ queries
    def list_assets(self, project: Project) -> list[Asset]:
        return list(
            self.db.scalars(
                select(Asset)
                .where(Asset.project_id == project.id)
                .order_by(Asset.created_at.asc(), Asset.id.asc())
            )
        )

    def _owned_asset(
        self, workspace: Workspace, asset_id: str, project: Project | None = None
    ) -> tuple[Asset, Project]:
        asset = self.db.get(Asset, asset_id)
        if asset is None:
            raise AssetNotFound(asset_id)
        if project is not None:
            if asset.project_id != project.id:
                raise AssetNotFound(asset_id)
            return asset, project
        owner = self.db.get(Project, asset.project_id)
        if owner is None or owner.deleted_at is not None or owner.workspace_id != workspace.id:
            raise AssetNotFound(asset_id)
        return asset, owner

    def get_asset(self, workspace: Workspace, project: Project | None, asset_id: str) -> Asset:
        asset, _owner = self._owned_asset(workspace, asset_id, project)
        return asset

    def resolve_owned(self, workspace: Workspace, asset_id: str) -> tuple[Asset, Project]:
        return self._owned_asset(workspace, asset_id)


    def _validate_import_url(self, url: str) -> str:
        raw = (url or "").strip()
        parsed = urlparse(raw)
        if parsed.scheme not in ("http", "https"):
            raise AssetValidationError("Поддерживаются только http/https URL")
        host = (parsed.hostname or "").lower()
        if not host:
            raise AssetValidationError("Некорректный URL")
        if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
            raise AssetValidationError("Локальные URL запрещены")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved):
            raise AssetValidationError("Локальные URL запрещены")
        return raw

    def import_from_url(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        url: str,
        filename: str | None = None,
        kind: str | None = None,
        role: str | None = None,
        sync: bool = True,
    ) -> UploadResult:
        safe_url = self._validate_import_url(url)
        req = Request(safe_url, headers={"User-Agent": "acf-studio/1.0"})
        project_dir = self.project_dir(user.id, project.id)
        project_dir.mkdir(parents=True, exist_ok=True)
        uploads_dir = project_dir / ".uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        temp_path = uploads_dir / f"{uuid.uuid4().hex}.part"
        content_type = None
        try:
            with urlopen(req, timeout=30) as resp:  # noqa: S310 - URL validated above
                content_type = resp.headers.get_content_type()
                # derive name
                name = filename
                if not name:
                    path_name = Path(urlparse(resp.geturl()).path).name
                    name = path_name or "imported_asset"
                clean_name = sanitize_filename(name)
                resolved_kind, mime = infer_kind_and_mime(clean_name, kind=kind, content_type=content_type)
                role_value = (role or AssetRole.SOURCE).strip().lower()
                try:
                    resolved_role = AssetRole(role_value).value
                except ValueError as exc:
                    raise AssetValidationError(f"Некорректная роль ассета: {role_value}") from exc

                digest = hashlib.sha256()
                size = 0
                with temp_path.open("wb") as target:
                    while True:
                        chunk = resp.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > self.settings.max_upload_bytes:
                            raise AssetValidationError(f"Файл превышает лимит ({self.settings.max_upload_bytes} байт)")
                        digest.update(chunk)
                        target.write(chunk)
            if size == 0:
                raise AssetValidationError("Файл пустой")
            sha256 = digest.hexdigest()

            existing = self.db.scalar(select(Asset).where(Asset.project_id == project.id, Asset.sha256 == sha256))
            if existing is not None:
                temp_path.unlink(missing_ok=True)
                repaired = self._repair_local_file(existing, sha256)
                if repaired:
                    existing.status = AssetStatus.READY.value
                    self.db.commit()
                manifest = read_manifest(project_dir)
                return UploadResult(asset=existing, deduped=True, manifest=manifest, sync=None)

            asset_id = str(uuid.uuid4())
            folder = KIND_FOLDERS[resolved_kind]
            relative = self._unique_relative_path(project_dir, folder, clean_name, asset_id)
            target_path = project_dir / relative
            target_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp_path, target_path)
        finally:
            temp_path.unlink(missing_ok=True)

        self._store_in_cache(target_path, sha256)
        probe = probe_media(target_path, self.settings, kind=resolved_kind)
        meta = probe.to_dict()
        meta["original_name"] = clean_name
        meta["source_url"] = safe_url
        local_path = f"{user.id}/projects/{project.id}/{relative.as_posix()}"
        asset = Asset(
            id=asset_id,
            project_id=project.id,
            kind=resolved_kind,
            role=resolved_role,
            original_name=clean_name,
            local_path=local_path,
            sha256=sha256,
            size_bytes=size,
            mime=mime,
            duration_sec=probe.duration_sec,
            width=probe.width,
            height=probe.height,
            fps=probe.fps,
            status=AssetStatus.READY.value,
            meta_json=meta,
        )
        self.db.add(asset)
        self.db.commit()

        def _mutate(manifest: ProjectManifest) -> bool:
            ref = asset_ref(asset, user_id=user.id, project_id=project.id)
            manifest.assets = [item for item in manifest.assets if item.id != asset.id] + [ref]
            return True

        outcome, manifest = self.projects.mutate_manifest(
            user=user, workspace=workspace, project=project, mutate=_mutate, sync=sync
        )
        return UploadResult(asset=asset, deduped=False, manifest=manifest, sync=outcome)
    # ------------------------------------------------------------------ upload
    def upload(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        stream: BinaryIO,
        filename: str,
        kind: str | None = None,
        role: str | None = None,
        content_type: str | None = None,
        sync: bool = True,
    ) -> UploadResult:
        clean_name = sanitize_filename(filename)
        resolved_kind, mime = infer_kind_and_mime(
            clean_name, kind=kind, content_type=content_type
        )
        role_value = (role or AssetRole.SOURCE).strip().lower()
        try:
            resolved_role = AssetRole(role_value).value
        except ValueError as exc:
            raise AssetValidationError(f"Неизвестная роль ассета: {role_value}") from exc

        project_dir = self.project_dir(user.id, project.id)
        project_dir.mkdir(parents=True, exist_ok=True)
        uploads_dir = project_dir / ".uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        temp_path = uploads_dir / f"{uuid.uuid4().hex}.part"

        digest = hashlib.sha256()
        size = 0
        try:
            with temp_path.open("wb") as target:
                while True:
                    chunk = stream.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.settings.max_upload_bytes:
                        raise AssetValidationError(
                            f"Файл превышает лимит загрузки ({self.settings.max_upload_bytes} байт)"
                        )
                    digest.update(chunk)
                    target.write(chunk)
            if size == 0:
                raise AssetValidationError("Файл пустой")
            sha256 = digest.hexdigest()

            existing = self.db.scalar(
                select(Asset).where(Asset.project_id == project.id, Asset.sha256 == sha256)
            )
            if existing is not None:
                temp_path.unlink(missing_ok=True)
                repaired = self._repair_local_file(existing, sha256)
                if repaired:
                    existing.status = AssetStatus.READY.value
                    self.db.commit()
                manifest = read_manifest(project_dir)
                return UploadResult(
                    asset=existing,
                    deduped=True,
                    manifest=manifest,
                    sync=None,
                )

            asset_id = str(uuid.uuid4())
            folder = KIND_FOLDERS[resolved_kind]
            relative = self._unique_relative_path(project_dir, folder, clean_name, asset_id)
            target_path = project_dir / relative
            target_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp_path, target_path)
        finally:
            temp_path.unlink(missing_ok=True)

        self._store_in_cache(target_path, sha256)

        probe = probe_media(target_path, self.settings, kind=resolved_kind)
        meta = probe.to_dict()
        meta["original_name"] = clean_name
        local_path = f"{user.id}/projects/{project.id}/{relative.as_posix()}"
        asset = Asset(
            id=asset_id,
            project_id=project.id,
            kind=resolved_kind,
            role=resolved_role,
            original_name=clean_name,
            local_path=local_path,
            sha256=sha256,
            size_bytes=size,
            mime=mime,
            duration_sec=probe.duration_sec,
            width=probe.width,
            height=probe.height,
            fps=probe.fps,
            status=AssetStatus.READY.value,
            meta_json=meta,
        )
        self.db.add(asset)
        self.db.commit()

        def _mutate(manifest: ProjectManifest) -> bool:
            ref = asset_ref(asset, user_id=user.id, project_id=project.id)
            manifest.assets = [item for item in manifest.assets if item.id != asset.id] + [ref]
            return True

        outcome, manifest = self.projects.mutate_manifest(
            user=user, workspace=workspace, project=project, mutate=_mutate, sync=sync
        )
        return UploadResult(asset=asset, deduped=False, manifest=manifest, sync=outcome)

    def _repair_local_file(self, asset: Asset, sha256: str) -> bool:
        path = self.resolve_asset_path(asset)
        if path.is_file():
            return False
        cached = self.cache_path(sha256)
        if cached.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cached, path)
            return True
        return False

    def _store_in_cache(self, source: Path, sha256: str) -> None:
        try:
            cache = self.cache_path(sha256)
            cache.parent.mkdir(parents=True, exist_ok=True)
            if not cache.is_file():
                tmp = cache.with_suffix(".tmp")
                shutil.copy2(source, tmp)
                os.replace(tmp, cache)
        except OSError:
            # Cache is an optimisation; upload must still succeed without it.
            return

    def _unique_relative_path(
        self, project_dir: Path, folder: str, filename: str, asset_id: str
    ) -> Path:
        candidate = Path(folder) / filename
        if not (project_dir / candidate).exists():
            return candidate
        stem = Path(filename).stem
        suffix = Path(filename).suffix
        return Path(folder) / f"{stem}__{asset_id[:8]}{suffix}"

    # ------------------------------------------------------------------ delete
    def delete(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        asset: Asset,
    ) -> SyncOutcome | None:
        tracks = list(self.db.scalars(select(Track).where(Track.asset_id == asset.id)))
        project_dir = self.project_dir(user.id, project.id)
        for track in tracks:
            analysis_path = track.analysis_path
            if analysis_path:
                track_dir = project_dir / Path(analysis_path).parent
                if track_dir.is_dir() and track_dir.name == track.id:
                    shutil.rmtree(track_dir, ignore_errors=True)
            self.db.delete(track)
        # Flush track deletions before the asset row so ON DELETE CASCADE does not race the ORM.
        self.db.flush()
        self.db.delete(asset)
        self.db.commit()

        local_file = self.resolve_asset_path(asset)
        with contextlib.suppress(OSError):
            local_file.unlink(missing_ok=True)

        removed_track_ids = {track.id for track in tracks}

        def _mutate(manifest: ProjectManifest) -> bool:
            changed = False
            remaining = [item for item in manifest.assets if item.id != asset.id]
            if len(remaining) != len(manifest.assets):
                manifest.assets = remaining
                changed = True
            if manifest.track is not None and manifest.track.asset_id == asset.id:
                manifest.track = None
                changed = True
            if manifest.analysis is not None and (
                manifest.analysis.track_id in removed_track_ids
                or manifest.track is None
            ):
                manifest.analysis = None
                changed = True
            return changed

        outcome, _ = self.projects.mutate_manifest(
            user=user, workspace=workspace, project=project, mutate=_mutate
        )
        return outcome
