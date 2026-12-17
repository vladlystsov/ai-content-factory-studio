from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.auth.google import OAuthError
from app.drive.client import DriveAuthError, DriveError
from app.drive.service import DriveNotConnected, DriveReauthRequired
from app.projects.service import ProjectCorruptError, ProjectNotFound, ProjectValidationError


def error_payload(code: str, message: str) -> dict:
    return {"detail": {"code": code, "message": message}}


def _response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=error_payload(code, message))


def register_exception_handlers(app: FastAPI) -> None:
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
