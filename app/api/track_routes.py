from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Response, status
from pydantic import Field

from app.api.deps import AuthDep, TrackServiceDep
from app.contracts import ACFModel
from app.jobs.service import active_job_for_track, active_jobs_by_track, job_dict
from app.tracks.service import AnalysisNotFound, track_detail, track_summary

router = APIRouter(prefix="/api", tags=["tracks"])


class TrackCreateRequest(ACFModel):
    asset_id: str = Field(min_length=1)
    title: str | None = Field(default=None, max_length=255)
    artist: str | None = Field(default=None, max_length=255)
    category: str | None = Field(default=None, max_length=32)


class TrackUpdateRequest(ACFModel):
    title: str | None = Field(default=None, max_length=255)
    artist: str | None = Field(default=None, max_length=255)
    category: str | None = Field(default=None, max_length=32)
    bpm: float | None = Field(default=None, gt=0, le=400)
    key_note: str | None = None
    key_mode: Literal["major", "minor"] | None = None
    genre: str | None = Field(default=None, max_length=64)
    mood: str | None = Field(default=None, max_length=64)
    language: str | None = Field(default=None, max_length=16)


class TrackAnalyzeRequest(ACFModel):
    classifier: str | None = Field(default=None, max_length=64)
    activate: bool = True


@router.post("/projects/{project_id}/tracks", status_code=status.HTTP_201_CREATED)
def create_track(
    project_id: str,
    payload: TrackCreateRequest,
    auth: AuthDep,
    service: TrackServiceDep,
    response: Response,
) -> dict[str, Any]:
    project = service.projects.get_project(auth.workspace, project_id)
    track, created, manifest, outcome = service.create_track(
        user=auth.user,
        workspace=auth.workspace,
        project=project,
        asset_id=payload.asset_id,
        title=payload.title,
        artist=payload.artist,
        category=payload.category,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    active = active_job_for_track(service.db, project.id, track.id)
    return {
        "track": track_detail(track, active_job=active),
        "created": created,
        "manifest": manifest.model_dump(mode="json"),
        "sync": outcome.to_dict() if outcome is not None else None,
    }


@router.get("/projects/{project_id}/tracks")
def list_tracks(
    project_id: str,
    auth: AuthDep,
    service: TrackServiceDep,
) -> dict[str, Any]:
    project = service.projects.get_project(auth.workspace, project_id)
    manifest = service.get_manifest(auth.user.id, project.id)
    tracks = service.list_tracks(project)
    active_jobs = active_jobs_by_track(service.db, project.id)
    return {
        "tracks": [
            track_summary(track, active_job=active_jobs.get(track.id)) for track in tracks
        ],
        "active_track_id": service.active_track_id(manifest, tracks),
    }


@router.get("/tracks/{track_id}")
def get_track(
    track_id: str,
    auth: AuthDep,
    service: TrackServiceDep,
) -> dict[str, Any]:
    track, project = service.get_track(auth.workspace, track_id)
    active = active_job_for_track(service.db, project.id, track.id)
    analysis = None
    if track.analysis_json is not None or track.analysis_path:
        try:
            analysis, *_ = service.analysis_bundle(user=auth.user, project=project, track=track)
        except AnalysisNotFound:
            analysis = None
    return {
        "track": track_detail(track, analysis=analysis, active_job=active),
    }


@router.post("/tracks/{track_id}/analyze", status_code=status.HTTP_202_ACCEPTED)
def analyze_track(
    track_id: str,
    auth: AuthDep,
    service: TrackServiceDep,
    payload: TrackAnalyzeRequest | None = None,
) -> dict[str, Any]:
    track, project = service.get_track(auth.workspace, track_id)
    request = payload or TrackAnalyzeRequest()
    job = service.start_analysis(
        project=project,
        track=track,
        classifier=request.classifier,
        activate=request.activate,
    )
    return {"job": job_dict(job), "job_id": job.id}


@router.get("/tracks/{track_id}/analysis")
def get_track_analysis(
    track_id: str,
    auth: AuthDep,
    service: TrackServiceDep,
) -> dict[str, Any]:
    track, project = service.get_track(auth.workspace, track_id)
    analysis, rel, version, analysis_version = service.analysis_bundle(
        user=auth.user, project=project, track=track
    )
    active = active_job_for_track(service.db, project.id, track.id)
    return {
        "track": track_detail(track, analysis=analysis, active_job=active),
        "analysis": analysis.model_dump(mode="json"),
        "path": rel,
        "version": version,
        "analysis_version": analysis_version,
    }


@router.patch("/tracks/{track_id}")
def update_track(
    track_id: str,
    payload: TrackUpdateRequest,
    auth: AuthDep,
    service: TrackServiceDep,
) -> dict[str, Any]:
    track, project = service.get_track(auth.workspace, track_id)
    fields = payload.model_dump(exclude_unset=True)
    manifest, outcome = service.update_track(
        user=auth.user,
        workspace=auth.workspace,
        project=project,
        track=track,
        fields=fields,
    )
    active = active_job_for_track(service.db, project.id, track.id)
    return {
        "track": track_detail(track, active_job=active),
        "manifest": manifest.model_dump(mode="json"),
        "sync": outcome.to_dict() if outcome is not None else None,
    }
