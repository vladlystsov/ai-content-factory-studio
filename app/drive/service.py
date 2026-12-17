from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.google import GoogleOAuthClient, OAuthError
from app.config import Settings
from app.db.models import OAuthToken, User
from app.drive.client import DriveClient, DriveError
from app.security.crypto import TokenCipher, TokenCipherError
from app.utils.time import utcnow

TOKEN_EXPIRY_BUFFER = timedelta(seconds=60)


class DriveNotConnected(RuntimeError):
    """The user has no Google Drive connection (local mode)."""


class DriveReauthRequired(RuntimeError):
    """The stored Google token is missing/revoked and the user must sign in again."""


class DriveService:
    """Resolves encrypted OAuth tokens into authorized Drive clients."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        cipher: TokenCipher,
        oauth: GoogleOAuthClient,
        drive_factory: Callable[[str], DriveClient],
    ) -> None:
        self.db = db
        self.settings = settings
        self.cipher = cipher
        self.oauth = oauth
        self.drive_factory = drive_factory

    def _token_row(self, user_id: str) -> OAuthToken | None:
        return self.db.scalar(
            select(OAuthToken).where(
                OAuthToken.user_id == user_id, OAuthToken.provider == "google"
            )
        )

    def has_drive(self, user_id: str) -> bool:
        row = self._token_row(user_id)
        if row is None or row.reauth_required:
            return False
        return bool(row.access_token_enc or row.refresh_token_enc)

    def needs_reauth(self, user_id: str) -> bool:
        row = self._token_row(user_id)
        return bool(row is not None and row.reauth_required)

    def has_token_record(self, user_id: str) -> bool:
        return self._token_row(user_id) is not None

    def ensure_access_token(self, user: User) -> str:
        row = self._token_row(user.id)
        if row is None or (row.access_token_enc is None and row.refresh_token_enc is None):
            raise DriveNotConnected("Google Drive не подключён")
        if row.reauth_required:
            raise DriveReauthRequired("Требуется повторный вход через Google")

        now = utcnow()
        if row.access_token_enc and row.expires_at and row.expires_at > now + TOKEN_EXPIRY_BUFFER:
            try:
                return self.cipher.decrypt_str(row.access_token_enc)
            except TokenCipherError:
                pass  # try refresh; if that is impossible we ask for re-login

        refresh_raw: str | None = None
        if row.refresh_token_enc:
            try:
                refresh_raw = self.cipher.decrypt_str(row.refresh_token_enc)
            except TokenCipherError as exc:
                self._mark_reauth(row, "token_decrypt_failed")
                raise DriveReauthRequired("Сохранённый токен Google повреждён — войдите снова") from exc
        if not refresh_raw:
            self._mark_reauth(row, "missing_refresh_token")
            raise DriveReauthRequired("Нет refresh token Google — войдите снова")

        try:
            bundle = self.oauth.refresh_token(refresh_token=refresh_raw)
        except OAuthError as exc:
            if _is_permanent_oauth_error(exc.code):
                self._mark_reauth(row, exc.code)
                raise DriveReauthRequired(
                    "Google отклонил сохранённый токен — войдите снова"
                ) from exc
            raise DriveError(None, f"не удалось обновить токен Google: {exc.code}") from exc

        row.access_token_enc = self.cipher.encrypt_str(bundle.access_token)
        if bundle.refresh_token:
            row.refresh_token_enc = self.cipher.encrypt_str(bundle.refresh_token)
        row.expires_at = now + timedelta(seconds=bundle.expires_in)
        if bundle.scope:
            row.scopes = bundle.scope
        row.reauth_required = False
        row.last_refresh_error = None
        self.db.commit()
        return bundle.access_token

    def _mark_reauth(self, row: OAuthToken, code: str) -> None:
        row.reauth_required = True
        row.last_refresh_error = code[:200]
        self.db.commit()

    @contextmanager
    def client(self, user: User) -> Iterator[DriveClient]:
        access_token = self.ensure_access_token(user)
        client = self.drive_factory(access_token)
        try:
            yield client
        finally:
            client.close()


def _is_permanent_oauth_error(code: str) -> bool:
    if code in {"invalid_grant", "unauthorized_client", "invalid_client", "access_denied"}:
        return True
    return code.startswith("http_4") and code not in {"http_408", "http_429"}
