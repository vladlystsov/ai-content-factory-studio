from __future__ import annotations

import shutil
import uuid
from collections.abc import Callable
from typing import Any

from app.analysis.analyzer import AnalysisError, TrackAnalyzer
from app.analysis.classify import ClassifierUnavailable, get_classifier
from app.config import Settings
from app.db.models import Asset, Project, Track, User, Workspace
from app.drive.client import DriveClient
from app.drive.service import DriveService
from app.jobs.runtime import JobCancelled, JobContext, JobHandler
from app.projects.service import ProjectService
from app.security.crypto import TokenCipher
from app.tracks.service import TrackService


def _restore_project_status(ctx: JobContext, project_id: str, track_id: str) -> None:
    ctx.db.rollback()
    project = ctx.db.get(Project, project_id)
    if project is None:
        return
    track = ctx.db.get(Track, track_id)
    project.status = "ready" if track is not None and track.analysis_json is not None else "draft"
    ctx.db.commit()


def _resolve_audio_path(
    settings: Settings, asset_path: str, sha256: str
) -> tuple[Any, bool]:
    path = settings.workspace_root / asset_path
    if path.is_file():
        return path, False
    cached = settings.workspace_root / "cache" / sha256
    if cached.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cached, path)
        return path, True
    raise AnalysisError("Аудиофайл не найден локально — загрузите его повторно")


def make_analyze_track_handler(
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> JobHandler:
    def handle(ctx: JobContext) -> dict[str, Any]:
        payload = dict(ctx.payload or {})
        track_id = str(payload.get("track_id") or "")
        classifier_name = str(payload.get("classifier") or ctx.settings.genre_classifier or "heuristic")
        activate = bool(payload.get("activate", True))

        project = ctx.db.get(Project, ctx.project_id)
        if project is None or project.deleted_at is not None:
            raise AnalysisError("Проект не найден")
        track = ctx.db.get(Track, track_id)
        if track is None or track.project_id != project.id:
            raise AnalysisError("Трек не найден")
        asset = ctx.db.get(Asset, track.asset_id)
        if asset is None:
            raise AnalysisError("Аудиофайл трека не найден")
        workspace = ctx.db.get(Workspace, project.workspace_id)
        if workspace is None:
            raise AnalysisError("Рабочее пространство не найдено")
        user = ctx.db.get(User, workspace.user_id)
        if user is None:
            raise AnalysisError("Пользователь не найден")

        try:
            audio_path, repaired = _resolve_audio_path(
                ctx.settings, asset.local_path, asset.sha256
            )
            if repaired:
                asset.status = "ready"
                ctx.db.commit()

            classifier = get_classifier(classifier_name)
            analyzer = TrackAnalyzer(classifier=classifier)

            def progress(stage: str, value: float) -> None:
                mapped = 0.05 + max(0.0, min(1.0, value)) * 0.9
                ctx.progress(stage, min(0.97, mapped))

            ctx.progress("preparing", 0.02)
            analysis = analyzer.analyze(
                audio_path,
                track_id=track.id,
                settings=ctx.settings,
                progress=progress,
            )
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
                device_id=ctx.settings.device_id
                or f"worker-{uuid.uuid4().hex[:8]}",
                drive=drive,
            )
            tracks = TrackService(db=ctx.db, settings=ctx.settings, projects=projects)
            ctx.progress("saving", 0.97)
            ref = tracks.save_analysis_result(
                user=user,
                workspace=workspace,
                project=project,
                track=track,
                analysis=analysis,
                activate=activate,
            )
            project.status = "ready"
            ctx.db.commit()
            return {
                "track_id": track.id,
                "path": ref.path,
                "version": ref.version,
                "analysis_version": ref.analysis_version,
                "bpm": analysis.bpm,
                "sections": len(analysis.sections),
                "genre": analysis.genre.label if analysis.genre else None,
                "mood": analysis.mood.label if analysis.mood else None,
            }
        except JobCancelled:
            _restore_project_status(ctx, project.id, track.id)
            raise
        except ClassifierUnavailable as exc:
            _restore_project_status(ctx, project.id, track.id)
            raise AnalysisError(str(exc)) from exc
        except Exception:
            _restore_project_status(ctx, project.id, track.id)
            raise

    return handle
