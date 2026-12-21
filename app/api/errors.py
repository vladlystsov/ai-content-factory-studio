from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.assets.library import LibraryError
from app.assets.service import AssetNotFound, AssetValidationError
from app.auth.google import OAuthError
from app.drive.client import DriveAuthError, DriveError
from app.drive.service import DriveNotConnected, DriveReauthRequired
from app.footage.errors import (
    EdlNotFound,
    EdlValidationError,
    FontNotFound,
    FontValidationError,
    FootageNotFound,
    FootageValidationError,
    StyleValidationError,
)
from app.jobs.service import JobNotFound, JobValidationError
from app.lyrics.errors import LyricsFormatError, LyricsNotFound, LyricsValidationError
from app.projects.service import ProjectCorruptError, ProjectNotFound, ProjectValidationError
from app.promo.errors import PromoNotFound, PromoValidationError
from app.render.errors import RenderNotFound, RenderValidationError
from app.tracks.service import AnalysisNotFound, TrackNotFound, TrackValidationError


def error_payload(code: str, message: str) -> dict:
    return {"detail": {"code": code, "message": message}}


def _response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=error_payload(code, message))


LIBRARY_ERROR_STATUS = {
    "library_not_configured": 503,
    "library_asset_not_found": 404,
    "library_asset_not_cached": 404,
    "library_manifest_invalid": 502,
    "library_manifest_unavailable": 502,
    "library_download_failed": 502,
    "library_file_too_large": 413,
    "library_size_mismatch": 422,
    "library_sha256_mismatch": 422,
}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(LibraryError)
    async def _library_error(_request: Request, exc: LibraryError) -> JSONResponse:
        status_code = LIBRARY_ERROR_STATUS.get(exc.code, 502)
        return _response(status_code, exc.code, exc.message)

    @app.exception_handler(ProjectNotFound)
    async def _project_not_found(_request: Request, _exc: ProjectNotFound) -> JSONResponse:
        return _response(404, "project_not_found", "Проект не найден")

    @app.exception_handler(ProjectValidationError)
    async def _project_validation(_request: Request, exc: ProjectValidationError) -> JSONResponse:
        return _response(400, "invalid_project", str(exc))

    @app.exception_handler(ProjectCorruptError)
    async def _project_corrupt(_request: Request, exc: ProjectCorruptError) -> JSONResponse:
        return _response(409, "project_corrupt", str(exc))

    @app.exception_handler(DriveNotConnected)
    async def _drive_not_connected(_request: Request, exc: DriveNotConnected) -> JSONResponse:
        return _response(409, "drive_not_connected", str(exc))

    @app.exception_handler(DriveReauthRequired)
    async def _drive_reauth(_request: Request, exc: DriveReauthRequired) -> JSONResponse:
        return _response(401, "reauth_required", str(exc))

    @app.exception_handler(DriveAuthError)
    async def _drive_auth(_request: Request, exc: DriveAuthError) -> JSONResponse:
        return _response(
            status.HTTP_401_UNAUTHORIZED,
            "drive_auth_failed",
            "Google Drive отклонил токен — войдите через Google снова",
        )

    @app.exception_handler(DriveError)
    async def _drive_error(_request: Request, exc: DriveError) -> JSONResponse:
        return _response(502, "drive_error", exc.message or "Ошибка Google Drive")

    @app.exception_handler(OAuthError)
    async def _oauth_error(_request: Request, exc: OAuthError) -> JSONResponse:
        return _response(502, "oauth_error", f"Ошибка Google OAuth: {exc.code}")

    @app.exception_handler(AssetNotFound)
    async def _asset_not_found(_request: Request, _exc: AssetNotFound) -> JSONResponse:
        return _response(404, "asset_not_found", "Ассет не найден")

    @app.exception_handler(AssetValidationError)
    async def _asset_validation(_request: Request, exc: AssetValidationError) -> JSONResponse:
        return _response(400, "invalid_asset", str(exc))

    @app.exception_handler(TrackNotFound)
    async def _track_not_found(_request: Request, _exc: TrackNotFound) -> JSONResponse:
        return _response(404, "track_not_found", "Трек не найден")

    @app.exception_handler(TrackValidationError)
    async def _track_validation(_request: Request, exc: TrackValidationError) -> JSONResponse:
        return _response(400, "invalid_track", str(exc))

    @app.exception_handler(AnalysisNotFound)
    async def _analysis_not_found(_request: Request, exc: AnalysisNotFound) -> JSONResponse:
        return _response(404, "analysis_not_found", str(exc))

    @app.exception_handler(JobNotFound)
    async def _job_not_found(_request: Request, _exc: JobNotFound) -> JSONResponse:
        return _response(404, "job_not_found", "Задача не найдена")

    @app.exception_handler(JobValidationError)
    async def _job_validation(_request: Request, exc: JobValidationError) -> JSONResponse:
        return _response(400, "invalid_job", str(exc))

    @app.exception_handler(LyricsNotFound)
    async def _lyrics_not_found(_request: Request, _exc: LyricsNotFound) -> JSONResponse:
        return _response(404, "lyrics_not_found", "Текст трека ещё не сохранён")

    @app.exception_handler(LyricsValidationError)
    async def _lyrics_validation(_request: Request, exc: LyricsValidationError) -> JSONResponse:
        return _response(400, "invalid_lyrics", str(exc))

    @app.exception_handler(LyricsFormatError)
    async def _lyrics_format(_request: Request, exc: LyricsFormatError) -> JSONResponse:
        return _response(400, "invalid_lyrics_format", str(exc))

    @app.exception_handler(FootageNotFound)
    async def _footage_not_found(_request: Request, _exc: FootageNotFound) -> JSONResponse:
        return _response(404, "footage_not_found", "Футаж не найден")

    @app.exception_handler(FootageValidationError)
    async def _footage_validation(_request: Request, exc: FootageValidationError) -> JSONResponse:
        return _response(400, "invalid_footage", str(exc))

    @app.exception_handler(EdlNotFound)
    async def _edl_not_found(_request: Request, _exc: EdlNotFound) -> JSONResponse:
        return _response(404, "edl_not_found", "EDL для этого трека ещё не собран")

    @app.exception_handler(EdlValidationError)
    async def _edl_validation(_request: Request, exc: EdlValidationError) -> JSONResponse:
        return _response(400, "invalid_edl", str(exc))

    @app.exception_handler(FontNotFound)
    async def _font_not_found(_request: Request, _exc: FontNotFound) -> JSONResponse:
        return _response(404, "font_not_found", "Шрифт не найден")

    @app.exception_handler(FontValidationError)
    async def _font_validation(_request: Request, exc: FontValidationError) -> JSONResponse:
        return _response(400, "invalid_font", str(exc))

    @app.exception_handler(StyleValidationError)
    async def _style_validation(_request: Request, exc: StyleValidationError) -> JSONResponse:
        return _response(400, "invalid_style", str(exc))

    @app.exception_handler(RenderNotFound)
    async def _render_not_found(_request: Request, _exc: RenderNotFound) -> JSONResponse:
        return _response(404, "render_not_found", "Рендер не найден")

    @app.exception_handler(RenderValidationError)
    async def _render_validation(_request: Request, exc: RenderValidationError) -> JSONResponse:
        return _response(400, "invalid_render", str(exc))

    @app.exception_handler(PromoNotFound)
    async def _promo_not_found(_request: Request, _exc: PromoNotFound) -> JSONResponse:
        return _response(404, "promo_not_found", "Промо-план не найден")

    @app.exception_handler(PromoValidationError)
    async def _promo_validation(_request: Request, exc: PromoValidationError) -> JSONResponse:
        return _response(400, "invalid_promo", str(exc))
