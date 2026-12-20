from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.db.models import Project, Track, User, Workspace
from app.drive.client import DriveClient
from app.drive.service import DriveService
from app.footage.service import FootageService
from app.jobs.runtime import JobContext, JobHandler
from app.projects.service import ProjectService
from app.render.errors import RenderValidationError
from app.render.service import RenderService
from app.security.crypto import TokenCipher
from app.tracks.service import TrackService


def _resolve_context(
    ctx: JobContext,
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> tuple[User, Workspace, Project, Track, RenderService]:
    project = ctx.db.get(Project, ctx.project_id)
    if project is None or project.deleted_at is not None:
        raise RenderValidationError("Проект не найден")
    workspace = ctx.db.get(Workspace, project.workspace_id)
    if workspace is None:
        raise RenderValidationError("Рабочее пространство не найдено")
    user = ctx.db.get(User, workspace.user_id)
    if user is None:
        raise RenderValidationError("Пользователь не найден")

    track_id = str((ctx.payload or {}).get("track_id") or "")
    if not track_id:
        raise RenderValidationError("track_id обязателен для рендера")
    track = ctx.db.get(Track, track_id)
    if track is None or track.project_id != project.id:
        raise RenderValidationError("Трек не найден")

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
        device_id="job-runtime",
        drive=drive,
    )
    tracks = TrackService(db=ctx.db, settings=ctx.settings, projects=projects, runtime=None)
    footage = FootageService(db=ctx.db, settings=ctx.settings, projects=projects, tracks=tracks, runtime=None)
    service = RenderService(
        db=ctx.db,
        settings=ctx.settings,
        projects=projects,
        tracks=tracks,
        footage=footage,
        runtime=None,
    )
    return user, workspace, project, track, service


def make_render_video_handler(
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> JobHandler:
    def handler(ctx: JobContext) -> dict[str, Any] | None:
        payload = dict(ctx.payload or {})
        variants = int(payload.get("variants") or 1)
        seed = payload.get("seed")
        qa_strict = bool(payload.get("qa_strict", False))
        output_mode = str(payload.get("output_mode") or "video_audio")
        ctx.progress("starting render", 0.02)
        user, workspace, project, track, service = _resolve_context(
            ctx,
            cipher=cipher,
            oauth=oauth,
            drive_factory=drive_factory,
        )
        return service.run_render(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            job_id=ctx.job_id,
            variants=variants,
            seed=int(seed) if isinstance(seed, int) else None,
            qa_strict=qa_strict,
            output_mode=output_mode,
            progress=lambda stage, value: ctx.progress(stage, value),
        )

    return handler
