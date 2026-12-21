from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app.api.deps import AssetServiceDep, AuthDep, SettingsDep
from app.assets.service import asset_dict
from app.media.derivatives import (
    DEFAULT_THUMB_TIME,
    MediaDerivativeError,
    compute_waveform,
    derivatives_root,
    render_filmstrip,
    render_thumb,
)

MEDIA_CACHE_HEADERS = {"Cache-Control": "private, max-age=86400"}


class ImportUrlRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    kind: str | None = None
    role: str | None = None
    filename: str | None = None

router = APIRouter(prefix="/api", tags=["assets"])


@router.post("/projects/{project_id}/assets", status_code=status.HTTP_201_CREATED)
def upload_asset(
    project_id: str,
    auth: AuthDep,
    service: AssetServiceDep,
    response: Response,
    file: Annotated[UploadFile, File()],
    kind: Annotated[str | None, Form()] = None,
    role: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    project = service.projects.get_project(auth.workspace, project_id)
    result = service.upload(
        user=auth.user,
        workspace=auth.workspace,
        project=project,
        stream=file.file,
        filename=file.filename or "file",
        kind=kind,
        role=role,
        content_type=file.content_type,
    )
    if result.deduped:
        response.status_code = status.HTTP_200_OK
    return {
        "asset": asset_dict(result.asset, user_id=auth.user.id, project_id=project.id),
        "deduped": result.deduped,
        "manifest": result.manifest.model_dump(mode="json"),
        "sync": result.sync.to_dict() if result.sync is not None else None,
    }


@router.get("/projects/{project_id}/assets")
def list_assets(
    project_id: str,
    auth: AuthDep,
    service: AssetServiceDep,
) -> dict[str, Any]:
    project = service.projects.get_project(auth.workspace, project_id)
    assets = service.list_assets(project)
    return {
        "assets": [
            asset_dict(asset, user_id=auth.user.id, project_id=project.id) for asset in assets
        ]
    }


@router.delete("/assets/{asset_id}")
def delete_asset(
    asset_id: str,
    auth: AuthDep,
    service: AssetServiceDep,
) -> dict[str, Any]:
    asset, project = service.resolve_owned(auth.workspace, asset_id)
    outcome = service.delete(user=auth.user, workspace=auth.workspace, project=project, asset=asset)
    return {
        "deleted": True,
        "asset_id": asset_id,
        "sync": outcome.to_dict() if outcome is not None else None,
    }


@router.get("/assets/{asset_id}/stream")
def stream_asset(
    asset_id: str,
    auth: AuthDep,
    service: AssetServiceDep,
) -> FileResponse:
    asset, _project = service.resolve_owned(auth.workspace, asset_id)
    path = service.resolve_asset_path(asset)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "asset_file_missing", "message": "Файл ассета отсутствует локально"},
        )
    return FileResponse(
        path,
        media_type=asset.mime or "application/octet-stream",
        headers={
            "Content-Disposition": f'inline; filename="{asset.id}"',
            **MEDIA_CACHE_HEADERS,
        },
    )


def _asset_source(
    asset_id: str,
    auth: AuthDep,
    service: AssetServiceDep,
) -> tuple[Any, Any]:
    asset, _project = service.resolve_owned(auth.workspace, asset_id)
    source = service.resolve_existing_path(asset)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "asset_file_missing", "message": "Файл ассета не найден на диске"},
        )
    return asset, source


def _derivative_error(exc: MediaDerivativeError) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={"code": "derivative_failed", "message": str(exc)[:300]},
    )


@router.get("/assets/{asset_id}/waveform")
def asset_waveform(
    asset_id: str,
    auth: AuthDep,
    service: AssetServiceDep,
    settings: SettingsDep,
    bars: int = Query(default=160, ge=8, le=2000),
) -> JSONResponse:
    """Cached server-side waveform peaks so the browser never decodes media."""
    asset, source = _asset_source(asset_id, auth, service)
    cache_path = derivatives_root(settings) / asset.id / f"waveform-{bars}.json"
    try:
        payload = compute_waveform(
            source, bars=bars, cache_path=cache_path, settings=settings
        )
    except MediaDerivativeError as exc:
        raise _derivative_error(exc) from exc
    return JSONResponse(payload, headers=MEDIA_CACHE_HEADERS)


@router.get("/assets/{asset_id}/filmstrip")
def asset_filmstrip(
    asset_id: str,
    auth: AuthDep,
    service: AssetServiceDep,
    settings: SettingsDep,
    in_sec: float = Query(default=0.0, ge=0.0, le=86_400.0, alias="in"),
    out_sec: float = Query(default=0.0, ge=0.0, le=86_400.0, alias="out"),
    count: int = Query(default=5, ge=1, le=10),
) -> FileResponse:
    """Cached horizontal JPEG sprite with `count` frames for a timeline clip."""
    asset, source = _asset_source(asset_id, auth, service)
    duration = max(0.0, float(asset.duration_sec or 0.0))
    start = max(0.0, in_sec)
    end = max(start + 0.1, out_sec)
    if duration > 0:
        start = min(start, max(0.0, duration - 0.1))
        end = min(max(end, start + 0.1), duration)
    # Quantize so tiny float jitter in the EDL does not create cache misses.
    cache_name = f"filmstrip-{round(start, 2):.2f}-{round(end, 2):.2f}-{count}.jpg"
    destination = derivatives_root(settings) / asset.id / cache_name
    try:
        render_filmstrip(
            source,
            start=start,
            end=end,
            count=count,
            destination=destination,
            settings=settings,
        )
    except MediaDerivativeError as exc:
        raise _derivative_error(exc) from exc
    return FileResponse(
        destination,
        media_type="image/jpeg",
        headers={
            "Content-Disposition": f'inline; filename="{asset.id}-filmstrip.jpg"',
            **MEDIA_CACHE_HEADERS,
        },
    )


@router.get("/assets/{asset_id}/thumb")
def asset_thumb(
    asset_id: str,
    auth: AuthDep,
    service: AssetServiceDep,
    settings: SettingsDep,
    t: float = Query(default=DEFAULT_THUMB_TIME, ge=0.0, le=86_400.0),
) -> FileResponse:
    """Cached JPEG poster frame for footage cards and storyboards."""
    asset, source = _asset_source(asset_id, auth, service)
    duration = max(0.0, float(asset.duration_sec or 0.0))
    time_sec = max(0.0, t)
    if duration > 0:
        time_sec = min(time_sec, max(0.0, duration - 0.1))
    bucket = int(time_sec)
    destination = derivatives_root(settings) / asset.id / f"thumb-{bucket}.jpg"
    try:
        render_thumb(
            source,
            time_sec=float(bucket),
            destination=destination,
            settings=settings,
        )
    except MediaDerivativeError as exc:
        raise _derivative_error(exc) from exc
    return FileResponse(
        destination,
        media_type="image/jpeg",
        headers={
            "Content-Disposition": f'inline; filename="{asset.id}-thumb.jpg"',
            **MEDIA_CACHE_HEADERS,
        },
    )


@router.post("/projects/{project_id}/assets/import-url", status_code=status.HTTP_201_CREATED)
def import_asset_url(
    project_id: str,
    body: ImportUrlRequest,
    auth: AuthDep,
    service: AssetServiceDep,
    response: Response,
) -> dict[str, Any]:
    project = service.projects.get_project(auth.workspace, project_id)
    result = service.import_from_url(
        user=auth.user,
        workspace=auth.workspace,
        project=project,
        url=body.url,
        filename=body.filename,
        kind=body.kind,
        role=body.role,
    )
    if result.deduped:
        response.status_code = status.HTTP_200_OK
    return {
        "asset": asset_dict(result.asset, user_id=auth.user.id, project_id=project.id),
        "deduped": result.deduped,
        "manifest": result.manifest.model_dump(mode="json"),
        "sync": result.sync.to_dict() if result.sync is not None else None,
    }
