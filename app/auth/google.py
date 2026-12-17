from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote, urlencode

import httpx

from app.config import Settings

DRIVE_SCOPE_FULL = "https://www.googleapis.com/auth/drive"
DRIVE_SCOPE_FILE = "https://www.googleapis.com/auth/drive.file"
BASE_SCOPES = ("openid", "email", "profile")


def scopes_for_drive_mode(mode: str) -> list[str]:
    if mode == "file":
        return [*BASE_SCOPES, DRIVE_SCOPE_FILE]
    return [*BASE_SCOPES, DRIVE_SCOPE_FULL]


class OAuthError(RuntimeError):
    """OAuth failure with a machine-readable code (never contains tokens)."""

    def __init__(self, code: str, description: str = "") -> None:
        self.code = code
        self.description = description
        super().__init__(f"{code}: {description}" if description else code)


@dataclass(frozen=True)
class OAuthTokenBundle:
    access_token: str
    refresh_token: str | None
    expires_in: int
    scope: str
    token_type: str = "Bearer"


@dataclass(frozen=True)
class GoogleUserInfo:
    sub: str
    email: str
    name: str
    picture_url: str | None = None
    locale: str | None = None


class GoogleOAuthClient:
    """Minimal Google OAuth client (Authorization Code + PKCE, token refresh, revoke)."""

    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        self.settings = settings
        self._transport = transport

    def _http(self) -> httpx.Client:
        return httpx.Client(timeout=self.settings.oauth_timeout_sec, transport=self._transport)

    def build_authorize_url(
        self,
        *,
        scopes: list[str],
        state: str,
        code_challenge: str,
        redirect_uri: str | None = None,
    ) -> str:
        if not self.settings.google_client_id:
            raise OAuthError("google_not_configured", "GOOGLE_CLIENT_ID is not set")
        params = {
            "client_id": self.settings.google_client_id,
            "redirect_uri": redirect_uri or self.settings.google_redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
        }
        return f"{self.settings.google_authorize_url}?{urlencode(params, quote_via=quote)}"

    def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str
    ) -> OAuthTokenBundle:
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": self.settings.google_client_id or "",
            "client_secret": self.settings.google_client_secret or "",
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }
        response = self._post_form(self.settings.google_token_url, data)
        return _parse_token_response(response)

    def refresh_token(self, *, refresh_token: str) -> OAuthTokenBundle:
        data = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": self.settings.google_client_id or "",
            "client_secret": self.settings.google_client_secret or "",
        }
        response = self._post_form(self.settings.google_token_url, data)
        return _parse_token_response(response)

    def fetch_userinfo(self, access_token: str) -> GoogleUserInfo:
        try:
            with self._http() as client:
                response = client.get(
                    self.settings.google_userinfo_url,
                    headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            raise OAuthError("network_error", type(exc).__name__) from exc
        if response.status_code >= 400:
            _raise_oauth_error(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise OAuthError("invalid_userinfo", "userinfo response is not JSON") from exc
        sub = str(payload.get("sub") or "").strip()
        if not sub:
            raise OAuthError("invalid_userinfo", "userinfo response has no sub")
        return GoogleUserInfo(
            sub=sub,
            email=str(payload.get("email") or ""),
            name=str(payload.get("name") or payload.get("email") or ""),
            picture_url=payload.get("picture"),
            locale=payload.get("locale"),
        )

    def revoke_token(self, token: str) -> None:
        response = self._post_form(self.settings.google_revoke_url, {"token": token})
        if response.status_code >= 400 and response.status_code != 400:
            # 400 means the token is already invalid/expired; nothing left to revoke.
            _raise_oauth_error(response)

    def _post_form(self, url: str, data: dict[str, str]) -> httpx.Response:
        try:
            with self._http() as client:
                return client.post(
                    url,
                    data=data,
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            raise OAuthError("network_error", type(exc).__name__) from exc


def _raise_oauth_error(response: httpx.Response) -> None:
    code = f"http_{response.status_code}"
    description = ""
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        raw_error = payload.get("error")
        if isinstance(raw_error, dict):
            code = str(raw_error.get("status") or raw_error.get("message") or code)
            description = str(raw_error.get("message") or "")
        elif raw_error:
            code = str(raw_error)
            description = str(payload.get("error_description") or "")
    raise OAuthError(code, description)


def _parse_token_response(response: httpx.Response) -> OAuthTokenBundle:
    if response.status_code >= 400:
        _raise_oauth_error(response)
    try:
        payload = response.json()
    except ValueError as exc:
        raise OAuthError("invalid_token_response", "token response is not JSON") from exc
    access_token = payload.get("access_token")
    if not access_token:
        raise OAuthError("invalid_token_response", "token response has no access_token")
    try:
        expires_in = int(payload.get("expires_in") or 0)
    except (TypeError, ValueError):
        expires_in = 0
    return OAuthTokenBundle(
        access_token=str(access_token),
        refresh_token=payload.get("refresh_token"),
        expires_in=expires_in if expires_in > 0 else 3600,
        scope=str(payload.get("scope") or ""),
        token_type=str(payload.get("token_type") or "Bearer"),
    )
