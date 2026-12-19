from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from app.db.models import Project, Track, User, Workspace
from app.drive.client import DriveClient
from app.drive.service import DriveService
from app.footage.errors import FootageValidationError
from app.footage.service import FootageService
from app.jobs.runtime import JobContext, JobHandler
from app.projects.service import ProjectService
from app.security.crypto import TokenCipher
from app.tracks.service import TrackService


def _resolve_context(
    ctx: JobContext,
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> tuple[User, Workspace, Project, FootageService]:
    project = ctx.db.get(Project, ctx.project_id)
    if project is None or project.deleted_at is not None:
        raise FootageValidationError("Проект не найден")
    workspace = ctx.db.get(Workspace, project.workspace_id)
    if workspace is None:
        raise FootageValidationError("Рабочее пространство не найдено")
    user = ctx.db.get(User, workspace.user_id)
    if user is None:
        raise FootageValidationError("Пользователь не найден")
    drive = DriveService(
        db=ctx.db,
        settings=ctx.settings,
        cipher=cipher,
        oauth=oauth,
        drive_factory=drive_factory,
    )
    projects = ProjectService(
        db=ctx.db,
        settings=ctx.settings,
        device_id=ctx.settings.device_id or f"worker-{uuid.uuid4().hex[:8]}",
        drive=drive,
    )
    tracks = TrackService(db=ctx.db, settings=ctx.settings, projects=projects)
    footage = FootageService(
        db=ctx.db,
        settings=ctx.settings,
        projects=projects,
        tracks=tracks,
    )
    return user, workspace, project, footage


def make_analyze_footage_handler(
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> JobHandler:
    def handle(ctx: JobContext) -> dict[str, Any]:
        user, _workspace, project, footage = _resolve_context(
            ctx, cipher=cipher, oauth=oauth, drive_factory=drive_factory
        )
        payload = dict(ctx.payload or {})
        raw_ids = payload.get("asset_ids")
        asset_ids = [str(item) for item in raw_ids] if isinstance(raw_ids, list) else None
        force = bool(payload.get("force", True))

        def progress(stage: str, value: float) -> None:
            ctx.progress(stage, 0.05 + max(0.0, min(1.0, value)) * 0.9)

        ctx.check_cancelled()
        return footage.run_analysis(
            user=user,
            project=project,
            asset_ids=asset_ids,
            force=force,
            progress=progress,
        )

    return handle


def make_plan_footage_handler(
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> JobHandler:
    def handle(ctx: JobContext) -> dict[str, Any]:
        user, workspace, project, footage = _resolve_context(
            ctx, cipher=cipher, oauth=oauth, drive_factory=drive_factory
        )
        payload = dict(ctx.payload or {})
        track_id = str(payload.get("track_id") or "")
        track = ctx.db.get(Track, track_id)
        if track is None or track.project_id != project.id:
            raise FootageValidationError("Трек не найден")

        def progress(stage: str, value: float) -> None:
            ctx.progress(stage, 0.05 + max(0.0, min(1.0, value)) * 0.9)

        ctx.check_cancelled()
        raw_limit = payload.get("duration_limit_sec")
        raw_start = payload.get("start_sec")
        return footage.run_plan(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            variant=int(payload.get("variant") or 1),
            seed=int(payload["seed"]) if payload.get("seed") is not None else None,
            keep_locked=bool(payload.get("keep_locked", True)),
            regenerate=bool(payload.get("regenerate", False)),
            duration_limit_sec=float(raw_limit) if raw_limit is not None else None,
            start_sec=float(raw_start) if raw_start is not None else None,
            start_mode=str(payload.get("start_mode") or "start"),
            allow_fallback_background=bool(payload.get("allow_fallback_background", False)),
            background_mode=str(payload.get("background_mode") or "auto"),
            progress=progress,
        )

    return handle


def make_preview_proxy_handler(
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> JobHandler:
    def handle(ctx: JobContext) -> dict[str, Any]:
        user, _workspace, project, footage = _resolve_context(
            ctx, cipher=cipher, oauth=oauth, drive_factory=drive_factory
        )
        payload = dict(ctx.payload or {})
        track_id = str(payload.get("track_id") or "") or None
        if track_id:
            track = ctx.db.get(Track, track_id)
            if track is None or track.project_id != project.id:
                raise FootageValidationError("Трек не найден")

        def progress(stage: str, value: float) -> None:
            ctx.progress(stage, 0.05 + max(0.0, min(1.0, value)) * 0.9)

        ctx.check_cancelled()
        return footage.build_proxies(
            user=user,
            project=project,
            track_id=track_id,
            progress=progress,
        )

    return handle
