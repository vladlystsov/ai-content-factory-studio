from __future__ import annotations

from typing import Any

from fastapi import APIRouter, status
from pydantic import Field

from app.api.deps import (
    AuthDep,
    DatabaseDep,
    JobRuntimeDep,
    LyricsServiceDep,
    ProjectServiceDep,
    PromoServiceDep,
    SettingsDep,
    TrackServiceDep,
)
from app.contracts.base import ACFModel
from app.jobs.service import create_job, job_dict
from app.motion.service import MotionService

router = APIRouter(prefix="/api", tags=["motion"])


def _service(
    settings: SettingsDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
    lyrics: LyricsServiceDep,
    promo: PromoServiceDep,
) -> MotionService:
    return MotionService(
        db=projects.db,
        settings=settings,
        projects=projects,
        tracks=tracks,
        lyrics=lyrics,
        promo=promo,
    )


@router.get("/tracks/{track_id}/motion/input")
def get_motion_input(
    track_id: str,
    auth: AuthDep,
    settings: SettingsDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
    lyrics: LyricsServiceDep,
    promo: PromoServiceDep,
) -> dict[str, Any]:
    service = _service(settings, projects, tracks, lyrics, promo)
    motion = service.build_input(workspace=auth.workspace, user=auth.user, track_id=track_id)
    return {"motion_input": motion.model_dump(mode="json")}


@router.post("/tracks/{track_id}/motion/build")
def build_motion_input(
    track_id: str,
    auth: AuthDep,
    settings: SettingsDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
    lyrics: LyricsServiceDep,
    promo: PromoServiceDep,
) -> dict[str, Any]:
    service = _service(settings, projects, tracks, lyrics, promo)
    motion, rel = service.build_and_save_input(workspace=auth.workspace, user=auth.user, track_id=track_id)
    return {"motion_input": motion.model_dump(mode="json"), "path": rel}

@router.post("/tracks/{track_id}/motion/build-llm")
def build_motion_input_llm(
    track_id: str,
    auth: AuthDep,
    settings: SettingsDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
    lyrics: LyricsServiceDep,
    promo: PromoServiceDep,
) -> dict[str, Any]:
    service = _service(settings, projects, tracks, lyrics, promo)
    motion, meta = service.build_input_with_llm(workspace=auth.workspace, user=auth.user, track_id=track_id)
    _motion, rel = service.save_input(workspace=auth.workspace, user=auth.user, track_id=track_id, motion=motion)
    return {"motion_input": motion.model_dump(mode="json"), "path": rel, "meta": meta}


class MotionRenderRequest(ACFModel):
    format: str = Field(default="webm", pattern="^(webm|mp4)$")
    attach_to_timeline: bool = False


@router.post("/tracks/{track_id}/motion/render-overlay", status_code=status.HTTP_202_ACCEPTED)
def render_motion_overlay(
    track_id: str,
    auth: AuthDep,
    tracks: TrackServiceDep,
    database: DatabaseDep,
    runtime: JobRuntimeDep,
    payload: MotionRenderRequest | None = None,
) -> dict[str, Any]:
    req = payload or MotionRenderRequest()
    track, project = tracks.get_track(auth.workspace, track_id)
    session = database.session_factory()
    try:
        job = create_job(
            session,
            job_type="render_motion_overlay",
            project_id=project.id,
            payload={
                "track_id": track.id,
                "format": req.format,
                "attach_to_timeline": req.attach_to_timeline,
            },
        )
    finally:
        session.close()
    runtime.submit(job.id, "render_motion_overlay")
    return {"job": job_dict(job), "job_id": job.id}
