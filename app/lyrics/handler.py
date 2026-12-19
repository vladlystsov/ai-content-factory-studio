from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from app.db.models import Project, Track, User, Workspace
from app.drive.client import DriveClient
from app.drive.service import DriveService
from app.jobs.runtime import JobCancelled, JobContext, JobHandler
from app.lyrics.service import LyricsService
from app.projects.service import ProjectService
from app.security.crypto import TokenCipher
from app.tracks.service import TrackService


def make_transcribe_lyrics_handler(
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> JobHandler:
    def handle(ctx: JobContext) -> dict[str, Any]:
        payload = dict(ctx.payload or {})
        track_id = str(payload.get("track_id") or "")
        provider = payload.get("provider")
        duration_limit_sec = payload.get("duration_limit_sec")
        text = payload.get("text")

        project = ctx.db.get(Project, ctx.project_id)
        if project is None or project.deleted_at is not None:
            raise RuntimeError("Проект не найден")
        track = ctx.db.get(Track, track_id)
        if track is None or track.project_id != project.id:
            raise RuntimeError("Трек не найден")
        workspace = ctx.db.get(Workspace, project.workspace_id)
        if workspace is None:
            raise RuntimeError("Workspace не найден")
        user = ctx.db.get(User, workspace.user_id)
        if user is None:
            raise RuntimeError("Пользователь не найден")

        ctx.progress("preparing", 0.05)
        ctx.check_cancelled()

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
        lyrics = LyricsService(settings=ctx.settings, projects=projects, tracks=tracks)

        ctx.progress("transcribing", 0.2)
        try:
            bundle = lyrics.transcribe(
                user=user,
                workspace=workspace,
                track_id=track.id,
                provider=str(provider) if provider else None,
                duration_limit_sec=float(duration_limit_sec) if duration_limit_sec is not None else None,
                text=str(text) if text else None,
                sync=True,
            )
        except JobCancelled:
            raise
        except Exception:
            raise

        ctx.progress("saving", 0.95)
        return {
            "track_id": track.id,
            "path": bundle.path,
            "version": bundle.document.version,
            "lines": len(bundle.document.lines),
            "source": bundle.document.source,
        }

    return handle
