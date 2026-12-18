from __future__ import annotations

import hashlib
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select

from app.auth.google import DRIVE_SCOPE_FILE, DRIVE_SCOPE_FULL
from app.db.models import OAuthToken, User, UserSession
from app.utils.time import utcnow
from tests.fakes import FakeDrive, FakeOAuth
from tests.helpers import complete_google_login, fake_client, login_google, start_google_login


def test_me_unauthenticated(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws") as (client, _oauth, _drive):
        response = client.get("/api/me")
    assert response.status_code == 200
    payload = response.json()
    assert payload["authenticated"] is False
    assert payload["user"] is None
    assert payload["drive"]["connected"] is False
    assert payload["auth"]["local_mode_enabled"] is True


def test_protected_routes_require_auth(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws") as (client, _oauth, _drive):
        for method, url in [
            ("get", "/api/projects"),
            ("post", "/api/projects"),
            ("get", "/api/storage"),
            ("post", "/api/drive/refresh"),
        ]:
            response = getattr(client, method)(url, json={}) if method == "post" else getattr(
                client, method
            )(url)
            assert response.status_code == 401, url
            assert response.json()["detail"]["code"] == "auth_required"


def test_real_authorize_url_contains_pkce_and_offline_params() -> None:
    from app.auth.google import GoogleOAuthClient, scopes_for_drive_mode
    from app.config import Settings

    settings = Settings(
        google_client_id="client-id.apps.googleusercontent.com",
        google_client_secret="secret",
        google_redirect_uri="http://127.0.0.1:8000/auth/google/callback",
    )
    client = GoogleOAuthClient(settings)
    url = client.build_authorize_url(
        scopes=scopes_for_drive_mode("full"),
        state="state-123",
        code_challenge="challenge-abc",
    )
    query = parse_qs(urlparse(url).query)
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert query["client_id"] == ["client-id.apps.googleusercontent.com"]
    assert query["redirect_uri"] == ["http://127.0.0.1:8000/auth/google/callback"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == [f"openid email profile {DRIVE_SCOPE_FULL}"]
    assert query["state"] == ["state-123"]
    assert query["code_challenge"] == ["challenge-abc"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]


def test_google_login_requires_configuration(tmp_path: Path) -> None:
    with fake_client(
        tmp_path / "ws",
        google_client_id="",
        google_client_secret="",
    ) as (client, _oauth, _drive):
        response = client.get("/auth/google/login", follow_redirects=False)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "google_not_configured"


def test_google_oauth_pkce_flow_stores_encrypted_tokens(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    oauth = FakeOAuth()
    drive = FakeDrive()
    with fake_client(
        workspace,
        oauth=oauth,
        drive=drive,
        google_client_id="client-id.apps.googleusercontent.com",
        google_client_secret="client-secret",
    ) as (client, _oauth, _drive):
        login_response = client.get("/auth/google/login", follow_redirects=False)
        assert login_response.status_code == 302
        location = login_response.headers["location"]
        query = parse_qs(urlparse(location).query)
        assert query["code_challenge_method"] == ["S256"]
        assert query["access_type"] == ["offline"]
        assert query["redirect_uri"] == ["http://127.0.0.1:8000/auth/google/callback"]
        assert DRIVE_SCOPE_FULL in query["scope"][0].split()
        assert "openid" in query["scope"][0].split()

        state = query["state"][0]
        code = oauth.issue_code(state)
        callback = client.get(
            "/auth/google/callback",
            params={"code": code, "state": state},
            follow_redirects=False,
        )
        assert callback.status_code == 302
        assert callback.headers["location"] == "/"
        assert "acf_session=" in callback.headers["set-cookie"]
        assert "HttpOnly" in callback.headers["set-cookie"]

        me = client.get("/api/me").json()
        assert me["authenticated"] is True
        assert me["user"]["email"] == "artist@example.com"
        assert me["drive"]["connected"] is True
        assert me["drive"]["reauth_required"] is False
        assert me["drive"]["scope_mode"] == "full"
        # Tokens must never be exposed to the frontend.
        me_text = client.get("/api/me").text
        assert "fake-access-" not in me_text
        assert "fake-refresh-" not in me_text
        assert "access_token" not in me_text
        assert "refresh_token" not in me_text

    # Inspect the SQLite database directly: tokens are encrypted at rest.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(f"sqlite:///{(workspace / 'acf.sqlite3').resolve().as_posix()}")
    with Session(engine) as db:
        token_row = db.scalar(select(OAuthToken))
        assert token_row is not None
        assert token_row.access_token_enc is not None
        assert token_row.refresh_token_enc is not None
        assert b"fake-access-" not in token_row.access_token_enc
        assert b"fake-refresh-" not in token_row.refresh_token_enc
        # Session tokens are stored only as SHA-256 hashes.
        session_row = db.scalar(select(UserSession))
        assert session_row is not None
        assert len(session_row.token_hash) == 64
    engine.dispose()


def test_oauth_state_is_single_use_and_validated(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, _oauth, _drive):
        state = start_google_login(client, oauth)
        code = oauth.issue_code(state)
        first = client.get(
            "/auth/google/callback", params={"code": code, "state": state}, follow_redirects=False
        )
        assert first.status_code == 302
        assert first.headers["location"] == "/"
        # Replaying the same state/code must fail.
        replay = client.get(
            "/auth/google/callback", params={"code": code, "state": state}, follow_redirects=False
        )
        assert replay.status_code == 302
        assert replay.headers["location"].startswith("/?auth=error")

        bad = client.get(
            "/auth/google/callback",
            params={"code": "x", "state": "never-issued"},
            follow_redirects=False,
        )
        assert bad.headers["location"].startswith("/?auth=error&reason=invalid_state")


def test_google_scope_mode_file(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        drive_scope="file",
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, _oauth, _drive):
        start_google_login(client, oauth)
        scopes = oauth.authorize_calls[-1]["scopes"]
        assert DRIVE_SCOPE_FILE in scopes
        assert DRIVE_SCOPE_FULL not in scopes


def test_post_login_redirect_is_local_only(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, _oauth, _drive):
        response = complete_google_login(client, oauth, next_path="//evil.example/steal")
        assert response.headers["location"] == "/"

        client.post("/api/auth/logout")
        response = complete_google_login(client, oauth, next_path="/?tab=projects")
        assert response.headers["location"] == "/?tab=projects"


def test_logout_revokes_token_and_clears_session(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, _oauth, _drive):
        login_google(client, oauth)
        assert client.get("/api/me").json()["authenticated"] is True

        response = client.post("/api/auth/logout")
        assert response.status_code == 200
        assert response.json() == {"ok": True}
        assert oauth.revoked_tokens, "refresh or access token should be revoked"
        assert client.get("/api/me").json()["authenticated"] is False
        assert client.get("/api/projects").status_code == 401


def test_google_callback_error_param_redirects_gracefully(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, _oauth, _drive):
        response = client.get(
            "/auth/google/callback",
            params={"error": "access_denied"},
            follow_redirects=False,
        )
        assert response.headers["location"] == "/?auth=error&reason=access_denied"


def test_local_mode_login_and_logout(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws") as (client, _oauth, _drive):
        response = client.post("/api/auth/local")
        assert response.status_code == 200
        payload = response.json()
        assert payload["user"]["is_local"] is True
        assert client.get("/api/me").json()["authenticated"] is True
        assert client.get("/api/me").json()["drive"]["connected"] is False
        client.post("/api/auth/logout")
        assert client.get("/api/me").json()["authenticated"] is False


def test_local_mode_can_be_disabled(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", local_mode_enabled=False) as (client, _oauth, _drive):
        response = client.post("/api/auth/local")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "local_mode_disabled"


def test_expired_access_token_is_refreshed_without_plaintext_leak(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, _oauth, _drive):
        login_google(client, oauth)
        app = client.app
        database = app.state.database
        with database.session_factory() as db:
            row = db.scalar(select(OAuthToken))
            assert row is not None
            old_access = app.state.cipher.decrypt_str(row.access_token_enc)
            row.expires_at = utcnow() - timedelta(minutes=5)
            db.commit()

        storage = client.get("/api/storage")
        assert storage.status_code == 200
        with database.session_factory() as db:
            row = db.scalar(select(OAuthToken))
            assert row is not None
            assert row.reauth_required is False
            new_access = app.state.cipher.decrypt_str(row.access_token_enc)
            assert new_access != old_access
            assert new_access.startswith("fake-access-")


def test_revoked_google_token_requires_reauth(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, oauth, _drive):
        login_google(client, oauth)
        database = client.app.state.database
        with database.session_factory() as db:
            row = db.scalar(select(OAuthToken))
            assert row is not None
            row.expires_at = utcnow() - timedelta(minutes=5)
            db.commit()
        oauth.refresh_error = "invalid_grant"

        storage = client.get("/api/storage")
        assert storage.status_code == 200
        drive_info = storage.json()["drive"]
        assert drive_info["connected"] is False
        assert drive_info["reauth_required"] is True

        me = client.get("/api/me").json()
        assert me["drive"]["connected"] is False
        assert me["drive"]["reauth_required"] is True

        # Re-login clears the reauth flag.
        login_google(client, oauth)
        assert client.get("/api/me").json()["drive"]["connected"] is True


def test_stored_token_is_encrypted_with_fernet(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    workspace = tmp_path / "ws"
    with fake_client(
        workspace,
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, _oauth, _drive):
        login_google(client, oauth)
        with client.app.state.database.session_factory() as db:
            row = db.scalar(select(OAuthToken))
            assert row is not None
            raw_access = client.app.state.cipher.decrypt_str(row.access_token_enc)
            raw_refresh = client.app.state.cipher.decrypt_str(row.refresh_token_enc)
        assert raw_access.startswith("fake-access-")
        assert raw_refresh.startswith("fake-refresh-")
        assert hashlib.sha256(raw_access.encode()).hexdigest() not in client.get("/api/me").text
    assert (workspace / ".token_key").is_file()


def test_session_persists_across_restart(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    oauth = FakeOAuth()
    drive = FakeDrive()
    settings_kwargs = {
        "oauth": oauth,
        "drive": drive,
        "google_client_id": "cid",
        "google_client_secret": "secret",
    }
    with fake_client(workspace, **settings_kwargs) as (client, _oauth, _drive):
        login_google(client, oauth)
        session_cookie = client.cookies.get("acf_session")
        assert session_cookie
        user_id = client.get("/api/me").json()["user"]["id"]

    with fake_client(workspace, **settings_kwargs) as (client, _oauth, _drive):
        client.cookies.set("acf_session", session_cookie)
        me = client.get("/api/me").json()
        assert me["authenticated"] is True
        assert me["user"]["id"] == user_id
        assert me["drive"]["connected"] is True
        # Same user row is reused, not duplicated.
        with client.app.state.database.session_factory() as db:
            assert len(db.scalars(select(User)).all()) == 1


def test_session_expiry_enforced(tmp_path: Path) -> None:
    oauth = FakeOAuth()
    with fake_client(
        tmp_path / "ws",
        oauth=oauth,
        google_client_id="cid",
        google_client_secret="secret",
    ) as (client, _oauth, _drive):
        login_google(client, oauth)
        with client.app.state.database.session_factory() as db:
            session_row = db.scalar(select(UserSession))
            assert session_row is not None
            session_row.expires_at = utcnow() - timedelta(seconds=1)
            db.commit()
        assert client.get("/api/me").json()["authenticated"] is False
