from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, File, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import AuthDep, StyleServiceDep
from app.contracts import StylePresetCreate
from app.styles.service import MAX_FONT_BYTES

router = APIRouter(prefix="/api", tags=["styles"])


@router.get("/fonts")
def list_fonts(auth: AuthDep, service: StyleServiceDep) -> dict[str, Any]:
    fonts = service.list_fonts(auth.user.id)
    return {"fonts": [font.model_dump(mode="json") for font in fonts]}


@router.post("/fonts", status_code=status.HTTP_201_CREATED)
def upload_font(
    auth: AuthDep,
    service: StyleServiceDep,
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    data = file.file.read(MAX_FONT_BYTES + 1)
    font = service.upload_font(
        user_id=auth.user.id,
        filename=file.filename or "font.ttf",
        data=data,
    )
    return {"font": font.model_dump(mode="json")}


@router.get("/fonts/{font_id}/file")
def download_font(
    font_id: str,
    auth: AuthDep,
    service: StyleServiceDep,
) -> FileResponse:
    path, mime = service.resolve_font_file(user_id=auth.user.id, font_id=font_id)
    return FileResponse(
        path,
        media_type=mime,
        headers={"Content-Disposition": f'inline; filename="{path.name}"'},
    )


@router.get("/presets")
def list_presets(auth: AuthDep, service: StyleServiceDep) -> dict[str, Any]:
    presets = service.list_presets(auth.user.id)
    return {"presets": [preset.model_dump(mode="json") for preset in presets]}


@router.post("/presets", status_code=status.HTTP_201_CREATED)
def create_preset(
    payload: StylePresetCreate,
    auth: AuthDep,
    service: StyleServiceDep,
) -> dict[str, Any]:
    preset = service.create_preset(user_id=auth.user.id, payload=payload)
    return {"preset": preset.model_dump(mode="json")}
