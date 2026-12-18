from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"


def _login_and_project(client: Any, name: str = "M5 Promo") -> tuple[str, str]:
    login = client.post("/api/auth/local")
    assert login.status_code == 200, login.text
    created = client.post("/api/projects", json={"name": name})
    assert created.status_code == 201, created.text
    return login.json()["user"]["id"], created.json()["project"]["id"]


def _upload_audio(client: Any, project_id: str) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": ("clicks.wav", (FIXTURES / "clicks.wav").read_bytes(), "audio/wav")},
    )
    assert response.status_code == 201, response.text
    return response.json()["asset"]


def _create_track(client: Any, project_id: str, audio_asset_id: str) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/tracks",
        json={"asset_id": audio_asset_id, "title": "My Song", "artist": "ACF"},
    )
    assert response.status_code == 201, response.text
    return response.json()["track"]


def test_generate_and_get_promo_plan(tmp_path: Path) -> None:
    workspace = tmp_path / "w"
    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        user_id, project_id = _login_and_project(client)
        audio = _upload_audio(client, project_id)
        track = _create_track(client, project_id, audio["id"])
        track_id = track["id"]

        generated = client.post(f"/api/tracks/{track_id}/promo/generate", json={"platform": "reels"})
        assert generated.status_code == 200, generated.text
        body = generated.json()
        promo = body["promo"]
        assert promo["track_id"] == track_id
        assert promo["video_hook"]
        assert promo["post_caption"]
        assert promo["filming_idea"]
        assert len(promo["promo_strategy"]) == 3
        assert promo["moment_analysis"]["hook_line"]
        assert promo["validation"]["schema"] == "pass"

        fetched = client.get(f"/api/tracks/{track_id}/promo")
        assert fetched.status_code == 200, fetched.text
        assert fetched.json()["promo"] == promo

        plan_path = workspace / user_id / "projects" / project_id / "tracks" / track_id / "promo_plan.json"
        assert plan_path.is_file()
