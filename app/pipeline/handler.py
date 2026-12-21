from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from app.db.models import Project, Track, User, Workspace
from app.drive.client import DriveClient
from app.drive.service import DriveService
from app.footage.service import FootageService
from app.jobs.runtime import JobContext, JobHandler
from app.lyrics.service import LyricsService
from app.projects.service import ProjectService
from app.render.service import RenderService
from app.security.crypto import TokenCipher
from app.tracks.service import TrackService


def make_quick_pipeline_handler(
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> JobHandler:
    def handle(ctx: JobContext) -> dict[str, Any]:
        payload = dict(ctx.payload or {})
        track_id = str(payload.get("track_id") or "")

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

        drive = DriveService(db=ctx.db, settings=ctx.settings, cipher=cipher, oauth=oauth, drive_factory=drive_factory)
        projects = ProjectService(db=ctx.db, settings=ctx.settings, device_id=ctx.settings.device_id or f"worker-{uuid.uuid4().hex[:8]}", drive=drive)
        tracks = TrackService(db=ctx.db, settings=ctx.settings, projects=projects)
        lyrics = LyricsService(settings=ctx.settings, projects=projects, tracks=tracks)
        footage = FootageService(db=ctx.db, settings=ctx.settings, projects=projects, tracks=tracks, runtime=None)
        render = RenderService(db=ctx.db, settings=ctx.settings, projects=projects, tracks=tracks, footage=footage, runtime=None)

        result: dict[str, Any] = {"track_id": track.id, "steps": []}

        # 1) Lyrics (optional)
        if bool(payload.get("transcribe", True)):
            ctx.progress("lyrics: transcribe", 0.1)
            ctx.check_cancelled()
            try:
                bundle = lyrics.transcribe(
                    user=user,
                    workspace=workspace,
                    track_id=track.id,
                    provider=(str(payload.get("transcribe_provider")) if payload.get("transcribe_provider") else None),
                    text=(str(payload.get("lyrics_text")) if payload.get("lyrics_text") else None),
                    sync=True,
                )
                result["lyrics"] = {"source": getattr(bundle.document, "source", None), "lines": len(bundle.document.lines or [])}
                result["steps"].append("lyrics")
            except Exception as exc:
                # fallback: keep going if draft exists / planning can still work
                result["lyrics_error"] = str(exc)

        # 2) Footage plan
        ctx.progress("footage: plan", 0.35)
        ctx.check_cancelled()
        plan = footage.run_plan(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            variant=int(payload.get("variant") or 1),
            seed=(int(payload["seed"]) if payload.get("seed") is not None else None),
            keep_locked=bool(payload.get("keep_locked", True)),
            regenerate=bool(payload.get("regenerate", False)),
            duration_limit_sec=(float(payload["duration_limit_sec"]) if payload.get("duration_limit_sec") is not None else None),
            start_sec=(float(payload["start_sec"]) if payload.get("start_sec") is not None else None),
            start_mode=str(payload.get("start_mode") or "start"),
            allow_fallback_background=bool(payload.get("allow_fallback_background", True)),
            background_mode=str(payload.get("background_mode") or "mood"),
            progress=lambda msg, p: ctx.progress(f"footage: {msg}", 0.35 + float(p) * 0.2),
        )
        result["plan"] = {
            "segments": int(plan.get("segments") or 0) if isinstance(plan, dict) else 0,
            "edl_id": plan.get("edl_id") if isinstance(plan, dict) else None,
            "duration_sec": plan.get("duration_sec") if isinstance(plan, dict) else None,
        }
        result["steps"].append("footage_plan")

        # 3) Render
        if bool(payload.get("render", True)):
            ctx.progress("render", 0.65)
            ctx.check_cancelled()
            render_result = render.run_render(
                user=user,
                workspace=workspace,
                project=project,
                track=track,
                job_id=ctx.job_id,
                variants=1,
                qa_strict=bool(payload.get("qa_strict", False)),
                output_mode=str(payload.get("output_mode") or "video_audio"),
                progress=lambda msg, p: ctx.progress(f"render: {msg}", 0.65 + float(p) * 0.25),
            )
            result["render"] = render_result
            result["steps"].append("render")

            # 4) Export to Drive (optional)
            if bool(payload.get("export_drive", False)):
                ctx.progress("export: drive", 0.95)
                ctx.check_cancelled()
                export = render.export_to_drive(user=user, workspace=workspace, job_id=ctx.job_id, variant=1, qa_strict=bool(payload.get("qa_strict", False)))
                result["export_drive"] = export
                result["steps"].append("export_drive")

        ctx.progress("done", 1.0)
        return result

    return handle
