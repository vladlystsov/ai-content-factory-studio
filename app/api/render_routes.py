from __future__ import annotations

import io
import zipfile
from typing import Any

from fastapi import APIRouter, Query, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import Field

from app.api.deps import AuthDep, RenderServiceDep, SettingsDep
from app.contracts import ACFModel
from app.jobs.service import job_dict
from app.render.errors import RenderValidationError

router = APIRouter(prefix="/api", tags=["render"])


class RenderRequest(ACFModel):
    variants: int = Field(default=1, ge=1, le=5)
    seed: int | None = None
    qa_strict: bool | None = None
    output_mode: str = Field(default="video_audio", pattern="^(video_audio|audio_only|both)$")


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
        output_mode=request.output_mode,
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
    kind: str = Query(default="video"),
) -> FileResponse:
    if kind == "audio":
        path = service.get_render_audio_path(
            user=auth.user,
            workspace=auth.workspace,
            job_id=job_id,
            variant=variant,
        )
        media = "audio/mp4" if path.suffix.lower() in {".m4a", ".mp4"} else "audio/mpeg"
        return FileResponse(path, media_type=media, filename=path.name)
    path = service.get_render_file_path(
        user=auth.user,
        workspace=auth.workspace,
        job_id=job_id,
        variant=variant,
    )
    return FileResponse(path, media_type="video/mp4", filename=path.name)


@router.get("/renders/{job_id}/contact-sheet")
def get_render_contact_sheet(
    job_id: str,
    auth: AuthDep,
    service: RenderServiceDep,
    variant: int = Query(default=1, ge=1, le=20),
) -> FileResponse:
    path = service.get_contact_sheet_path(
        user=auth.user,
        workspace=auth.workspace,
        job_id=job_id,
        variant=variant,
    )
    return FileResponse(path, media_type="image/jpeg", filename=path.name)


@router.get("/renders/{job_id}/export")
def export_render(
    job_id: str,
    auth: AuthDep,
    service: RenderServiceDep,
    settings: SettingsDep,
    variant: int = Query(default=1, ge=1, le=20),
    strict: bool | None = Query(default=None),
) -> StreamingResponse:
    report = service.get_render_report(
        user=auth.user,
        workspace=auth.workspace,
        job_id=job_id,
        variant=variant,
    )
    qa = report.get("qa") or {}
    qa_status = str(qa.get("status") or "")
    qa_strict = settings.qa_strict if strict is None else strict
    if qa_strict and qa_status == "fail":
        raise RenderValidationError("Экспорт заблокирован: QA статус fail (QA_STRICT=true)")

    paths = service.get_render_export_paths(
        user=auth.user,
        workspace=auth.workspace,
        job_id=job_id,
        variant=variant,
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, path in paths.items():
            if path.is_file():
                zf.write(path, arcname=name)
    buf.seek(0)
    filename = f"render_{job_id}_v{variant}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/renders/{job_id}/export/drive")
def export_render_drive(
    job_id: str,
    auth: AuthDep,
    service: RenderServiceDep,
    settings: SettingsDep,
    variant: int = Query(default=1, ge=1, le=20),
    strict: bool | None = Query(default=None),
) -> dict[str, Any]:
    qa_strict = settings.qa_strict if strict is None else strict
    return service.export_to_drive(
        user=auth.user,
        workspace=auth.workspace,
        job_id=job_id,
        variant=variant,
        qa_strict=qa_strict,
    )


class TelegramExportRequest(ACFModel):
    chat_id: str | None = None


@router.post("/renders/{job_id}/export/telegram")
def export_render_telegram(
    job_id: str,
    auth: AuthDep,
    service: RenderServiceDep,
    settings: SettingsDep,
    payload: TelegramExportRequest | None = None,
    variant: int = Query(default=1, ge=1, le=20),
    strict: bool | None = Query(default=None),
) -> dict[str, Any]:
    qa_strict = settings.qa_strict if strict is None else strict
    request = payload or TelegramExportRequest()
    return service.export_to_telegram(
        user=auth.user,
        workspace=auth.workspace,
        job_id=job_id,
        variant=variant,
        qa_strict=qa_strict,
        chat_id=request.chat_id,
    )
