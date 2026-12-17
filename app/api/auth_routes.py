from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse

from app import __version__
from app.api.deps import (
    AuthServiceDep,
    DriveServiceDep,
    OptionalAuthDep,
    SettingsDep,
)
from app.auth.google import OAuthError
from app.config import Settings
from app.db.models import User
from app.utils.device import resolve_device_id

logger = logging.getLogger(__name__)

auth_router = APIRouter(prefix="/auth", tags=["auth"])
api_auth_router = APIRouter(prefix="/api", tags=["auth"])


def safe_local_redirect(value: str | None) -> str:
    """Only allow same-origin absolute paths as post-login redirect targets."""
    if not value:
        return "/"
    candidate = value.strip()
    if not candidate.startswith("/") or candidate.startswith("//") or "\\" in candidate:
        return "/"
    return candidate


def user_payload(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "picture_url": user.picture_url,
        "locale": user.locale,
        "is_local": user.is_local,
    }


def _set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_ttl_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(key=settings.session_cookie_name, path="/")


def _client_meta(request: Request) -> tuple[str | None, str | None]:
    user_agent = request.headers.get("user-agent")
    ip = request.client.host if request.client else None
    return user_agent, ip


# ---------------------------------------------------------------------- Google OAuth
@auth_router.get("/google/login")
def google_login(
    settings: SettingsDep,
    auth: AuthServiceDep,
    next: Annotated[str, Query(alias="next")] = "/",
) -> RedirectResponse:
    try:
        start = auth.start_google_login(post_login_redirect=safe_local_redirect(next))
    except OAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": exc.code, "message": "Google OAuth не настроен"},
        ) from exc
    return RedirectResponse(url=start.authorize_url, status_code=status.HTTP_302_FOUND)


@auth_router.get("/google/callback")
def google_callback(
    request: Request,
    settings: SettingsDep,
    auth: AuthServiceDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    if error:
        return RedirectResponse(url=f"/?auth=error&reason={error}", status_code=status.HTTP_302_FOUND)
    if not code or not state:
        return RedirectResponse(url="/?auth=error&reason=missing_code", status_code=status.HTTP_302_FOUND)
    user_agent, ip = _client_meta(request)
    try:
        result = auth.finish_google_login(code=code, state=state, user_agent=user_agent, ip=ip)
    except OAuthError as exc:
        logger.warning("Google login failed: %s", exc.code)
        return RedirectResponse(
            url=f"/?auth=error&reason={exc.code}", status_code=status.HTTP_302_FOUND
        )
    response = RedirectResponse(
        url=safe_local_redirect(result.redirect_to), status_code=status.HTTP_302_FOUND
    )
    _set_session_cookie(response, settings, result.session_token)
    return response


# ---------------------------------------------------------------------- Local mode
@api_auth_router.post("/auth/local")
def local_login(
    request: Request,
    settings: SettingsDep,
    auth: AuthServiceDep,
) -> Response:
    user_agent, ip = _client_meta(request)
    try:
        result = auth.login_local(user_agent=user_agent, ip=ip)
    except OAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": exc.code, "message": "Локальный режим отключён"},
        ) from exc
    response = JSONResponse(
        {
            "user": user_payload(result.user),
            "redirect_to": safe_local_redirect(result.redirect_to),
        }
    )
    _set_session_cookie(response, settings, result.session_token)
    return response


@api_auth_router.post("/auth/logout")
def logout(
    request: Request,
    settings: SettingsDep,
    auth: AuthServiceDep,
) -> Response:
    raw_token = request.cookies.get(settings.session_cookie_name)
    auth.logout(raw_token)
    response = JSONResponse({"ok": True})
    _clear_session_cookie(response, settings)
    return response


# ---------------------------------------------------------------------- Session / settings
@api_auth_router.get("/me")
def me(
    auth: OptionalAuthDep,
    settings: SettingsDep,
    drive: DriveServiceDep,
) -> dict:
    google_configured = settings.google_configured
    if auth is None:
        return {
            "authenticated": False,
            "user": None,
            "workspace": None,
            "drive": {
                "connected": False,
                "reauth_required": False,
                "scope_mode": settings.drive_scope,
                "google_configured": google_configured,
            },
            "auth": {
                "google_configured": google_configured,
                "google_redirect_uri": settings.google_redirect_uri,
                "local_mode_enabled": settings.local_mode_enabled,
            },
        }
    user = auth.user
    return {
        "authenticated": True,
        "user": user_payload(user),
        "workspace": {
            "id": auth.workspace.id,
            "name": auth.workspace.name,
            "drive_root_id": auth.workspace.drive_root_id,
        },
        "drive": {
            "connected": drive.has_drive(user.id),
            "reauth_required": drive.needs_reauth(user.id),
            "scope_mode": settings.drive_scope,
            "google_configured": google_configured,
        },
        "auth": {
            "google_configured": google_configured,
            "google_redirect_uri": settings.google_redirect_uri,
            "local_mode_enabled": settings.local_mode_enabled,
        },
    }


@api_auth_router.get("/settings")
def get_public_settings(
    settings: SettingsDep,
    auth: OptionalAuthDep,
) -> dict:
    return {
        "app_name": settings.app_name,
        "version": __version__,
        "env": settings.env,
        "workspace_root": str(settings.workspace_root),
        "google_configured": settings.google_configured,
        "google_redirect_uri": settings.google_redirect_uri,
        "drive_scope": settings.drive_scope,
        "drive_root_folder": settings.drive_root_folder,
        "local_mode_enabled": settings.local_mode_enabled,
        "device_id": resolve_device_id(settings),
        "authenticated": auth is not None,
    }
