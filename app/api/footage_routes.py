from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import FileResponse

from app.api.deps import AssetServiceDep, AuthDep, FootageServiceDep
from app.contracts import (
    EditDecisionList,
    FootageAnalyzeRequest,
    FootagePatch,
    FootagePlanRequest,
    PreviewData,
)
from app.footage.service import EdlBundle
from app.jobs.service import job_dict

router = APIRouter(prefix="/api", tags=["footage"])


def _job_payload(job: Any) -> dict[str, Any]:
    return {"job": job_dict(job), "job_id": job.id}


def _edl_payload(bundle: EdlBundle, *, include_sync: bool = True) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "edl": bundle.edl.model_dump(mode="json", by_alias=True),
        "path": bundle.path,
        "version": bundle.version,
        "manifest": bundle.manifest.model_dump(mode="json"),
    }
    if include_sync:
        payload["sync"] = bundle.sync.to_dict() if bundle.sync is not None else None
    return payload


def _preview_payload(preview: PreviewData) -> dict[str, Any]:
    return {
        "edl": preview.edl.model_dump(mode="json", by_alias=True),
        "subtitle_events": [
            event.model_dump(mode="json") for event in preview.subtitle_events
        ],
        "proxy_urls": preview.proxy_urls,
        "proxies_ready": preview.proxies_ready,
        "audio_url": preview.audio_url,
    }


@router.get("/projects/{project_id}/footage")
def list_footage(
    project_id: str,
    auth: AuthDep,
    service: FootageServiceDep,
) -> dict[str, Any]:
    project = service.projects.get_project(auth.workspace, project_id)
    items = service.list_footage(user=auth.user, workspace=auth.workspace, project=project)
    return {"footage": [item.model_dump(mode="json") for item in items]}


@router.patch("/projects/{project_id}/footage/{asset_id}")
def update_footage(
    project_id: str,
    asset_id: str,
    payload: FootagePatch,
    auth: AuthDep,
    service: FootageServiceDep,
) -> dict[str, Any]:
    project = service.projects.get_project(auth.workspace, project_id)
    item = service.update_footage(
        user=auth.user,
        workspace=auth.workspace,
        project=project,
        asset_id=asset_id,
        patch=payload,
    )
    return {"footage": item.model_dump(mode="json")}


@router.post("/projects/{project_id}/footage/analyze", status_code=status.HTTP_202_ACCEPTED)
def analyze_footage(
    project_id: str,
    auth: AuthDep,
    service: FootageServiceDep,
    payload: FootageAnalyzeRequest | None = None,
) -> dict[str, Any]:
    project = service.projects.get_project(auth.workspace, project_id)
    request = payload or FootageAnalyzeRequest()
    job = service.start_analysis(workspace=auth.workspace, project=project, request=request)
    return _job_payload(job)


@router.post("/tracks/{track_id}/footage/plan", status_code=status.HTTP_202_ACCEPTED)
def plan_footage(
    track_id: str,
    auth: AuthDep,
    service: FootageServiceDep,
    payload: FootagePlanRequest | None = None,
) -> dict[str, Any]:
    request = payload or FootagePlanRequest()
    job = service.start_plan(workspace=auth.workspace, track_id=track_id, request=request)
    return _job_payload(job)


@router.post(
    "/tracks/{track_id}/footage/plan/regenerate", status_code=status.HTTP_202_ACCEPTED
)
def regenerate_footage_plan(
    track_id: str,
    auth: AuthDep,
    service: FootageServiceDep,
    payload: FootagePlanRequest | None = None,
) -> dict[str, Any]:
    request = payload or FootagePlanRequest()
    job = service.start_plan(
        workspace=auth.workspace,
        track_id=track_id,
        request=request,
        regenerate=True,
    )
    return _job_payload(job)


@router.get("/tracks/{track_id}/edl")
def get_edl(
    track_id: str,
    auth: AuthDep,
    service: FootageServiceDep,
) -> dict[str, Any]:
    bundle = service.get_edl(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
    )
    return _edl_payload(bundle, include_sync=False)


@router.put("/tracks/{track_id}/edl")
def save_edl(
    track_id: str,
    payload: EditDecisionList,
    auth: AuthDep,
    service: FootageServiceDep,
) -> dict[str, Any]:
    bundle = service.save_edl(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
        edl=payload,
    )
    return _edl_payload(bundle)


@router.get("/tracks/{track_id}/preview/data")
def get_preview_data(
    track_id: str,
    auth: AuthDep,
    service: FootageServiceDep,
) -> dict[str, Any]:
    preview = service.preview_data(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
    )
    return _preview_payload(preview)


@router.post("/tracks/{track_id}/preview/proxy", status_code=status.HTTP_202_ACCEPTED)
def build_preview_proxy(
    track_id: str,
    auth: AuthDep,
    service: FootageServiceDep,
) -> dict[str, Any]:
    job = service.start_proxy(workspace=auth.workspace, track_id=track_id)
    return _job_payload(job)


@router.get("/assets/{asset_id}/proxy")
def stream_proxy(
    asset_id: str,
    auth: AuthDep,
    service: FootageServiceDep,
    assets: AssetServiceDep,
) -> Response:
    asset = service.ensure_asset_in_workspace(auth.workspace, asset_id)
    proxy = service.proxy_file_for(asset.id)
    if proxy.is_file():
        return FileResponse(
            proxy,
            media_type="video/mp4",
            headers={
                "Content-Disposition": f'inline; filename="{asset.id}.mp4"',
                "Cache-Control": "private, max-age=86400",
            },
        )
    source = assets.resolve_existing_path(asset) or assets.resolve_asset_path(asset)
    if source.is_file():
        return FileResponse(
            source,
            media_type=asset.mime or "application/octet-stream",
            headers={
                "Content-Disposition": f'inline; filename="{asset.id}"',
                # Never cache the heavy original under the proxy URL: once the
                # 540p proxy is built the editor must pick it up immediately.
                "Cache-Control": "no-store",
            },
        )
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "proxy_not_found", "message": "Proxy и исходный файл не найдены"},
    )
