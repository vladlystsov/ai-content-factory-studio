from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.google import (
    GoogleOAuthClient,
    GoogleUserInfo,
    OAuthError,
    OAuthTokenBundle,
    scopes_for_drive_mode,
)
from app.config import Settings
from app.db.models import OAuthState, OAuthToken, User, UserSession, Workspace
from app.security.crypto import TokenCipher
from app.security.sessions import (
    generate_pkce_pair,
    generate_session_token,
    hash_session_token,
)
from app.utils.time import utcnow

logger = logging.getLogger(__name__)

LOCAL_USER_SUB = "local"
OAUTH_STATE_TTL = timedelta(minutes=10)


@dataclass(frozen=True)
class LoginStart:
    authorize_url: str
    state: str


@dataclass(frozen=True)
class LoginResult:
    user: User
    session_token: str
    expires_at: datetime
    redirect_to: str


def get_or_create_workspace(db: Session, user: User) -> Workspace:
    workspace = db.scalar(select(Workspace).where(Workspace.user_id == user.id))
    if workspace is None:
        workspace = Workspace(user_id=user.id, name="Personal")
        db.add(workspace)
        db.flush()
    return workspace


class AuthService:
    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        cipher: TokenCipher,
        oauth: GoogleOAuthClient,
    ) -> None:
        self.db = db
        self.settings = settings
        self.cipher = cipher
        self.oauth = oauth

    @property
    def google_login_available(self) -> bool:
        return self.settings.google_configured

    # ------------------------------------------------------------------ Google OAuth
    def start_google_login(self, *, post_login_redirect: str | None) -> LoginStart:
        if not self.google_login_available:
            raise OAuthError("google_not_configured", "GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set")

        now = utcnow()
        self.db.execute(delete(OAuthState).where(OAuthState.expires_at < now))

        state = secrets.token_urlsafe(32)
        verifier, challenge = generate_pkce_pair()
        self.db.add(
            OAuthState(
                state=state,
                code_verifier=verifier,
                redirect_uri=self.settings.google_redirect_uri,
                post_login_redirect=post_login_redirect,
                expires_at=now + OAUTH_STATE_TTL,
            )
        )
        self.db.commit()

        url = self.oauth.build_authorize_url(
            scopes=scopes_for_drive_mode(self.settings.drive_scope),
            state=state,
            code_challenge=challenge,
            redirect_uri=self.settings.google_redirect_uri,
        )
        return LoginStart(authorize_url=url, state=state)

    def finish_google_login(
        self,
        *,
        code: str,
        state: str,
        user_agent: str | None = None,
        ip: str | None = None,
    ) -> LoginResult:
        now = utcnow()
        state_row = self.db.get(OAuthState, state)
        if state_row is None or state_row.expires_at < now:
            if state_row is not None:
                self.db.delete(state_row)
                self.db.commit()
            raise OAuthError("invalid_state", "OAuth state is unknown or expired")

        redirect_to = state_row.post_login_redirect or "/"
        redirect_uri = state_row.redirect_uri
        verifier = state_row.code_verifier
        self.db.delete(state_row)
        self.db.flush()

        tokens = self.oauth.exchange_code(
            code=code, redirect_uri=redirect_uri, code_verifier=verifier
        )
        info = self.oauth.fetch_userinfo(tokens.access_token)
        user = self._upsert_google_user(info)
        get_or_create_workspace(self.db, user)
        self._store_google_tokens(user, tokens)
        raw_token, expires_at = self._create_session(user, user_agent=user_agent, ip=ip)
        self.db.commit()
        logger.info("Google login succeeded for user_id=%s", user.id)
        return LoginResult(
            user=user, session_token=raw_token, expires_at=expires_at, redirect_to=redirect_to
        )

    # ------------------------------------------------------------------ Local mode
    def login_local(
        self, *, user_agent: str | None = None, ip: str | None = None
    ) -> LoginResult:
        if not self.settings.local_mode_enabled:
            raise OAuthError("local_mode_disabled", "Local mode is disabled")
        user = self.db.scalar(select(User).where(User.google_sub == LOCAL_USER_SUB))
        if user is None:
            user = User(
                google_sub=LOCAL_USER_SUB,
                email="",
                name="Локальный пользователь",
                is_local=True,
            )
            self.db.add(user)
            self.db.flush()
        elif user.deleted_at is not None:
            user.deleted_at = None
        get_or_create_workspace(self.db, user)
        raw_token, expires_at = self._create_session(user, user_agent=user_agent, ip=ip)
        self.db.commit()
        return LoginResult(
            user=user, session_token=raw_token, expires_at=expires_at, redirect_to="/"
        )

    # ------------------------------------------------------------------ Sessions
    def resolve_session(self, raw_token: str | None) -> UserSession | None:
        if not raw_token:
            return None
        token_hash = hash_session_token(raw_token)
        session_row = self.db.scalar(
            select(UserSession).where(UserSession.token_hash == token_hash)
        )
        if session_row is None:
            return None
        if session_row.expires_at < utcnow():
            self.db.delete(session_row)
            self.db.commit()
            return None
        user = self.db.get(User, session_row.user_id)
        if user is None or user.deleted_at is not None:
            return None
        return session_row

    def logout(self, raw_session_token: str | None) -> None:
        if not raw_session_token:
            return
        token_hash = hash_session_token(raw_session_token)
        session_row = self.db.scalar(
            select(UserSession).where(UserSession.token_hash == token_hash)
        )
        if session_row is None:
            return
        user_id = session_row.user_id
        self.db.delete(session_row)
        token_row = self.db.scalar(
            select(OAuthToken).where(
                OAuthToken.user_id == user_id, OAuthToken.provider == "google"
            )
        )
        revoke_candidates: list[str] = []
        if token_row is not None:
            for enc in (token_row.refresh_token_enc, token_row.access_token_enc):
                if enc:
                    try:
                        revoke_candidates.append(self.cipher.decrypt_str(enc))
                    except Exception:  # noqa: BLE001 - corrupted token must not block logout
                        logger.warning("could not decrypt stored token during logout")
            self.db.delete(token_row)
        self.db.commit()

        for token in revoke_candidates:
            try:
                self.oauth.revoke_token(token)
                break
            except Exception as exc:  # noqa: BLE001 - best effort, network may be offline
                logger.info("token revoke failed during logout: %s", type(exc).__name__)

    # ------------------------------------------------------------------ Internals
    def _create_session(
        self, user: User, *, user_agent: str | None, ip: str | None
    ) -> tuple[str, datetime]:
        raw_token = generate_session_token()
        expires_at = utcnow() + timedelta(days=self.settings.session_ttl_days)
        self.db.add(
            UserSession(
                user_id=user.id,
                token_hash=hash_session_token(raw_token),
                expires_at=expires_at,
                user_agent=(user_agent or "")[:512] or None,
                ip=ip,
            )
        )
        return raw_token, expires_at

    def _upsert_google_user(self, info: GoogleUserInfo) -> User:
        user = self.db.scalar(select(User).where(User.google_sub == info.sub))
        if user is None:
            user = User(
                google_sub=info.sub,
                email=info.email,
                name=info.name,
                picture_url=info.picture_url,
                locale=info.locale,
                is_local=False,
            )
            self.db.add(user)
            self.db.flush()
            return user
        user.email = info.email
        user.name = info.name
        user.picture_url = info.picture_url
        user.locale = info.locale
        user.is_local = False
        user.deleted_at = None
        return user

    def _store_google_tokens(self, user: User, tokens: OAuthTokenBundle) -> None:
        row = self.db.scalar(
            select(OAuthToken).where(
                OAuthToken.user_id == user.id, OAuthToken.provider == "google"
            )
        )
        if row is None:
            row = OAuthToken(user_id=user.id, provider="google")
            self.db.add(row)

        row.access_token_enc = self.cipher.encrypt_str(tokens.access_token)
        if tokens.refresh_token:
            row.refresh_token_enc = self.cipher.encrypt_str(tokens.refresh_token)
        # Google may omit refresh_token on repeated consent; keep the previously stored one.
        row.scopes = tokens.scope
        row.expires_at = utcnow() + timedelta(seconds=tokens.expires_in)
        row.reauth_required = False
        row.last_refresh_error = None
