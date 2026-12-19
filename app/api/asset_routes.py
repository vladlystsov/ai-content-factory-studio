from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.deps import AssetServiceDep, AuthDep
from app.assets.service import asset_dict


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
        headers={"Content-Disposition": f'inline; filename="{asset.id}"'},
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
