from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status

from app.api.deps import AuthDep, LyricsServiceDep
from app.contracts import LyricsDocument
from app.lyrics.service import LyricsBundle

router = APIRouter(prefix="/api", tags=["lyrics"])


def _bundle_payload(bundle: LyricsBundle) -> dict[str, Any]:
    return {
        "lyrics": bundle.document.model_dump(mode="json"),
        "lrc": bundle.lrc,
        "path": bundle.path,
        "version": bundle.document.version,
        "manifest": bundle.manifest.model_dump(mode="json"),
        "sync": bundle.sync.to_dict() if bundle.sync is not None else None,
    }


@router.get("/tracks/{track_id}/lyrics")
def get_lyrics(
    track_id: str,
    auth: AuthDep,
    service: LyricsServiceDep,
) -> dict[str, Any]:
    bundle = service.get(user=auth.user, workspace=auth.workspace, track_id=track_id)
    return _bundle_payload(bundle)


@router.put("/tracks/{track_id}/lyrics")
def save_lyrics(
    track_id: str,
    payload: LyricsDocument,
    auth: AuthDep,
    service: LyricsServiceDep,
) -> dict[str, Any]:
    bundle = service.save(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
        document=payload,
    )
    return _bundle_payload(bundle)


@router.post("/tracks/{track_id}/lyrics/import")
def import_lyrics(
    track_id: str,
    auth: AuthDep,
    service: LyricsServiceDep,
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    data = file.file.read()
    bundle = service.import_bytes(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
        filename=file.filename or "lyrics.txt",
        data=data,
    )
    return _bundle_payload(bundle)


@router.get("/tracks/{track_id}/lyrics/export")
def export_lyrics(
    track_id: str,
    auth: AuthDep,
    service: LyricsServiceDep,
    format: Literal["lrc", "srt", "ass"] = Query(default="lrc"),
    enhanced: bool = Query(default=False),
) -> Response:
    text, media_type, filename = service.export(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
        fmt=format,
        enhanced=enhanced,
    )
    return Response(
        content=text.encode("utf-8"),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/tracks/{track_id}/lyrics/validate")
def validate_lyrics(
    track_id: str,
    payload: LyricsDocument,
    auth: AuthDep,
    service: LyricsServiceDep,
) -> dict[str, Any]:
    normalized, flags, issues = service.validate(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
        document=payload,
    )
    return {
        "flags": flags.model_dump(mode="json"),
        "issues": issues,
        "lyrics": normalized.model_dump(mode="json"),
        "normalized_text": normalized.normalized_text,
    }


@router.post("/tracks/{track_id}/lyrics/generate", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def generate_lyrics(track_id: str) -> dict[str, Any]:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail={
            "code": "lyrics_generation_unavailable",
            "message": (
                "Автогенерация LRC появится после E1 (Whisper/forced alignment). "
                "Пока используйте импорт .lrc/.srt/.txt или ручной редактор."
            ),
        },
    )
