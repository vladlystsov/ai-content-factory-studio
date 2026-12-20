from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.api.deps import (
    AuthDep,
    LyricsServiceDep,
    ProjectServiceDep,
    PromoServiceDep,
    SettingsDep,
    TrackServiceDep,
)
from app.motion.service import MotionService

router = APIRouter(prefix="/api", tags=["motion"])


def _service(settings: SettingsDep, projects: ProjectServiceDep, tracks: TrackServiceDep, lyrics: LyricsServiceDep, promo: PromoServiceDep) -> MotionService:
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
