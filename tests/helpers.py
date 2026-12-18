from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.fakes import FakeDrive, FakeOAuth


@contextmanager
def fake_client(
    workspace_root: Path,
    *,
    oauth: FakeOAuth | None = None,
    drive: FakeDrive | None = None,
    **settings_kwargs: object,
) -> Iterator[tuple[TestClient, FakeOAuth, FakeDrive]]:
    oauth_client = oauth or FakeOAuth()
    fake_drive = drive or FakeDrive()
    # Tests must never reach a real LLM endpoint, even if a local .env enables one.
    settings_kwargs.setdefault("llm_provider", "none")
    settings = Settings(workspace_root=workspace_root, env="test", **settings_kwargs)
    app = create_app(settings, oauth=oauth_client, drive_factory=fake_drive.client)
    with TestClient(app) as client:
        yield client, oauth_client, fake_drive


def start_google_login(client: TestClient, oauth: FakeOAuth, *, next_path: str = "/") -> str:
    """Begin OAuth login and return the `state` Google would echo back."""
    response = client.get(
        "/auth/google/login", params={"next": next_path}, follow_redirects=False
    )
    assert response.status_code == 302
    location = response.headers["location"]
    state = parse_qs(urlparse(location).query)["state"][0]
    return state


def complete_google_login(
    client: TestClient,
    oauth: FakeOAuth,
    *,
    next_path: str = "/",
    follow_redirects: bool = False,
):  # type: ignore[no-untyped-def]
    state = start_google_login(client, oauth, next_path=next_path)
    code = oauth.issue_code(state)
    return client.get(
        "/auth/google/callback",
        params={"code": code, "state": state},
        follow_redirects=follow_redirects,
    )


def login_google(client: TestClient, oauth: FakeOAuth) -> None:
    response = complete_google_login(client, oauth)
    assert response.status_code == 302, response.text
    assert response.headers["location"] == "/"
