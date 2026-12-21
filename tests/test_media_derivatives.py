from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.media.tools import find_ffmpeg_tool
from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"
CLIPS = FIXTURES / "clips"
HAS_FFMPEG = find_ffmpeg_tool("ffmpeg", None) is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg is not installed")


def _login_and_project(client: Any, name: str = "Media Derivatives") -> tuple[str, str]:
    login = client.post("/api/auth/local")
    assert login.status_code == 200, login.text
    created = client.post("/api/projects", json={"name": name})
    assert created.status_code == 201, created.text
    return login.json()["user"]["id"], created.json()["project"]["id"]


def _upload(
    client: Any,
    project_id: str,
    path: Path,
    *,
    mime: str,
) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": (path.name, path.read_bytes(), mime)},
    )
    assert response.status_code == 201, response.text
    return response.json()["asset"]


def test_waveform_for_wav_is_cached_and_returns_peaks(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        audio = _upload(client, project_id, FIXTURES / "clicks.wav", mime="audio/wav")

        response = client.get(f"/api/assets/{audio['id']}/waveform?bars=64")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["bars"] == 64
        assert len(payload["peaks"]) == 64
        assert max(payload["peaks"]) > 0
        assert payload["silent"] is False
        assert "max-age" in response.headers["cache-control"]

        cache_file = workspace / "cache" / "derivatives" / audio["id"] / "waveform-64.json"
        assert cache_file.is_file()
        cached_response = client.get(f"/api/assets/{audio['id']}/waveform?bars=64")
        assert cached_response.json() == payload
        assert cached_response.headers["cache-control"] == response.headers["cache-control"]

        assert client.get(f"/api/assets/{audio['id']}/waveform?bars=4").status_code == 422
        assert client.get("/api/assets/missing/waveform").status_code == 404


def test_derivatives_require_auth(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        audio = _upload(client, project_id, FIXTURES / "clicks.wav", mime="audio/wav")
        client.cookies.clear()
        assert client.get(f"/api/assets/{audio['id']}/waveform").status_code == 401
        assert client.get(f"/api/assets/{audio['id']}/thumb").status_code == 401
        assert client.get(f"/api/assets/{audio['id']}/filmstrip").status_code == 401


@needs_ffmpeg
def test_video_filmstrip_and_thumb_sprites_are_cached(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        clip = _upload(client, project_id, CLIPS / "clip_01.mp4", mime="video/mp4")

        filmstrip = client.get(
            f"/api/assets/{clip['id']}/filmstrip", params={"in": 0.5, "out": 2.5, "count": 5}
        )
        assert filmstrip.status_code == 200, filmstrip.text
        assert filmstrip.headers["content-type"].startswith("image/jpeg")
        assert filmstrip.content[:2] == b"\xff\xd8"
        assert "max-age" in filmstrip.headers["cache-control"]
        filmstrip_cache = (
            workspace
            / "cache"
            / "derivatives"
            / clip["id"]
            / "filmstrip-0.50-2.50-5.jpg"
        )
        assert filmstrip_cache.is_file()
        second = client.get(
            f"/api/assets/{clip['id']}/filmstrip", params={"in": 0.5, "out": 2.5, "count": 5}
        )
        assert second.status_code == 200
        assert second.content == filmstrip.content

        # Out-of-range in/out points are clamped to the asset duration.
        clamped = client.get(
            f"/api/assets/{clip['id']}/filmstrip", params={"in": 100, "out": 101, "count": 3}
        )
        assert clamped.status_code == 200, clamped.text
        assert clamped.content[:2] == b"\xff\xd8"

        thumb = client.get(f"/api/assets/{clip['id']}/thumb")
        assert thumb.status_code == 200, thumb.text
        assert thumb.headers["content-type"].startswith("image/jpeg")
        assert thumb.content[:2] == b"\xff\xd8"
        assert (workspace / "cache" / "derivatives" / clip["id"] / "thumb-1.jpg").is_file()
        # Timestamps past the end fall back to the first frame instead of failing.
        late = client.get(f"/api/assets/{clip['id']}/thumb", params={"t": 100})
        assert late.status_code == 200, late.text
        assert late.content[:2] == b"\xff\xd8"

        waveform = client.get(f"/api/assets/{clip['id']}/waveform?bars=32")
        assert waveform.status_code == 200, waveform.text
        assert len(waveform.json()["peaks"]) == 32


@needs_ffmpeg
def test_video_thumb_url_points_to_poster_endpoint(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        _user_id, project_id = _login_and_project(client)
        clip = _upload(client, project_id, CLIPS / "clip_01.mp4", mime="video/mp4")
        footage = client.get(f"/api/projects/{project_id}/footage")
        assert footage.status_code == 200, footage.text
        item = footage.json()["footage"][0]
        assert item["asset_id"] == clip["id"]
        assert item["thumb_url"] == f"/api/assets/{clip['id']}/thumb"
        poster = client.get(item["thumb_url"])
        assert poster.status_code == 200
        assert poster.headers["content-type"].startswith("image/jpeg")
