from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Query, Response, UploadFile, status
from pydantic import Field

from app.api.deps import AuthDep, DatabaseDep, JobRuntimeDep, LyricsServiceDep, SettingsDep
from app.contracts import ACFModel, LyricsDocument
from app.jobs.service import create_job, job_dict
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


@router.post("/tracks/{track_id}/lyrics/generate")
def generate_lyrics(
    track_id: str,
    auth: AuthDep,
    service: LyricsServiceDep,
    duration_limit_sec: float | None = Query(default=None, ge=5.0, le=600.0),
) -> dict[str, Any]:
    bundle = service.generate_draft(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
        duration_limit_sec=duration_limit_sec,
    )
    return _bundle_payload(bundle)

@router.get("/lyrics/transcribers")
def list_lyrics_transcribers(settings: SettingsDep) -> dict[str, Any]:
    from app.lyrics.transcribe import is_whisper_model_available

    has_model = is_whisper_model_available(settings)
    return {
        "default": settings.lyrics_transcriber,
        "items": [
            {"id": "draft", "label": "Draft (тайминг по секциям/тексту)", "available": True},
            {
                "id": "faster-whisper",
                "label": "Faster-Whisper (распознавание аудио)",
                "available": has_model,
                "requires_model_path": True,
            },
            {
                "id": "align",
                "label": "Align (текст + тайминги Whisper)",
                "available": True,
                "requires_model_path": False,
            },
            {
                "id": "whisper-nbest",
                "label": "Whisper N-best (pure B, медленнее)",
                "available": has_model,
                "requires_model_path": True,
            },
            {
                "id": "vosk",
                "label": "Vosk (фонетический лексикон/Kaldi)",
                "available": bool((settings.vosk_model_path or "").strip()) or (settings.workspace_root / "models" / "vosk").exists(),
                "requires_model_path": True,
            },
        ],
    }


class LyricsTranscribeRequest(ACFModel):
    provider: str | None = Field(default=None, max_length=64)
    duration_limit_sec: float | None = Field(default=None, ge=5.0, le=3600.0)
    text: str | None = Field(default=None, max_length=20000)


@router.post("/tracks/{track_id}/lyrics/transcribe", status_code=status.HTTP_202_ACCEPTED)
def transcribe_lyrics(
    track_id: str,
    auth: AuthDep,
    service: LyricsServiceDep,
    database: DatabaseDep,
    runtime: JobRuntimeDep,
    payload: LyricsTranscribeRequest | None = None,
    provider: str | None = Query(default=None, max_length=64),
    duration_limit_sec: float | None = Query(default=None, ge=5.0, le=3600.0),
) -> dict[str, Any]:
    req = payload or LyricsTranscribeRequest()
    track, project = service.tracks.get_track(auth.workspace, track_id)
    session = database.session_factory()
    try:
        job = create_job(
            session,
            job_type="transcribe_lyrics",
            project_id=project.id,
            payload={
                "track_id": track.id,
                "provider": req.provider or provider,
                "duration_limit_sec": req.duration_limit_sec or duration_limit_sec,
                "text": req.text,
            },
        )
    finally:
        session.close()
    runtime.submit(job.id, "transcribe_lyrics")
    return {"job": job_dict(job), "job_id": job.id}
