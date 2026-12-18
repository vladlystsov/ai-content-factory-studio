from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, status
from fastapi.responses import FileResponse
from pydantic import Field

from app.api.deps import AuthDep, RenderServiceDep
from app.contracts import ACFModel
from app.jobs.service import job_dict

router = APIRouter(prefix="/api", tags=["render"])


class RenderRequest(ACFModel):
    variants: int = Field(default=1, ge=1, le=5)
    seed: int | None = None
    qa_strict: bool | None = None


@router.post("/tracks/{track_id}/render", status_code=status.HTTP_202_ACCEPTED)
def render_track(
    track_id: str,
    auth: AuthDep,
    service: RenderServiceDep,
    payload: RenderRequest | None = None,
) -> dict[str, Any]:
    request = payload or RenderRequest()
    job = service.start_render(
        workspace=auth.workspace,
        track_id=track_id,
        variants=request.variants,
        seed=request.seed,
        qa_strict=request.qa_strict,
    )
    return {"job": job_dict(job), "job_id": job.id}


@router.get("/renders/{job_id}/qa")
def get_render_qa(
    job_id: str,
    auth: AuthDep,
    service: RenderServiceDep,
    variant: int = Query(default=1, ge=1, le=20),
) -> dict[str, Any]:
    return service.get_render_report(
        user=auth.user,
        workspace=auth.workspace,
        job_id=job_id,
        variant=variant,
    )


@router.get("/renders/{job_id}/file")
def get_render_file(
    job_id: str,
    auth: AuthDep,
    service: RenderServiceDep,
    variant: int = Query(default=1, ge=1, le=20),
) -> FileResponse:
    path = service.get_render_file_path(
        user=auth.user,
        workspace=auth.workspace,
        job_id=job_id,
        variant=variant,
    )
    return FileResponse(path, media_type="video/mp4", filename=path.name)
