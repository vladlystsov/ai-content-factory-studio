from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.motion import handler as motion_handler
from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"


def _setup_track(client: Any) -> tuple[str, str, str]:
    assert client.post("/api/auth/local").status_code == 200
    project_id = client.post("/api/projects", json={"name": "Motion"}).json()["project"]["id"]
    audio = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": ("clicks.wav", (FIXTURES / "clicks.wav").read_bytes(), "audio/wav")},
    ).json()["asset"]
    track_id = client.post(
        f"/api/projects/{project_id}/tracks", json={"asset_id": audio["id"]}
    ).json()["track"]["id"]
    return project_id, track_id, audio["id"]


def test_motion_render_uses_absolute_paths_and_registers_streamable_asset(
    tmp_path: Path, monkeypatch: Any
) -> None:
    captured: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        captured["cmd"] = cmd
        captured["cwd"] = kwargs.get("cwd")
        out_path = Path(cmd[cmd.index("ACFMotion") + 1])
        props_arg = next(arg for arg in cmd if arg.startswith("--props="))
        props_path = Path(props_arg.split("=", 1)[1])
        assert out_path.is_absolute(), cmd
        assert props_path.is_absolute(), cmd
        assert props_path.is_file(), props_path
        captured["props"] = json.loads(props_path.read_text(encoding="utf-8"))
        out_path.write_bytes(b"fake-webm-overlay")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(motion_handler, "_find_npx", lambda: "npx")
    monkeypatch.setattr(motion_handler, "_find_browser_executable", lambda: None)
    monkeypatch.setattr(motion_handler, "subprocess", SimpleNamespace(run=fake_run))

    # Use a relative workspace root like the real .env (ACF_WORKSPACE_ROOT=workspace).
    with fake_client(Path("workspace"), jobs_inline=True) as (client, _oauth, _drive):
        _project_id, track_id, _audio_id = _setup_track(client)
        started = client.post(
            f"/api/tracks/{track_id}/motion/render-overlay", json={"format": "webm"}
        )
        assert started.status_code == 202, started.text
        job = client.get(f"/api/jobs/{started.json()['job_id']}").json()["job"]
        assert job["status"] == "done", job
        assert captured["props"]["track_id"] == track_id
        assert captured["cwd"] == str(Path(motion_handler.__file__).resolve().parents[2] / "remotion")

        asset_id = job["result"]["overlay_asset_id"]
        stream = client.get(f"/api/assets/{asset_id}/stream")
        assert stream.status_code == 200, stream.text
        assert stream.content == b"fake-webm-overlay"


def test_motion_render_replaces_overlay_track_instead_of_duplicating(
    tmp_path: Path, monkeypatch: Any
) -> None:
    def fake_run(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        out_path = Path(cmd[cmd.index("ACFMotion") + 1])
        out_path.write_bytes(b"fake-webm-overlay")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(motion_handler, "_find_npx", lambda: "npx")
    monkeypatch.setattr(motion_handler, "_find_browser_executable", lambda: None)
    monkeypatch.setattr(motion_handler, "subprocess", SimpleNamespace(run=fake_run))

    with fake_client(Path("workspace"), jobs_inline=True) as (client, _oauth, _drive):
        _project_id, track_id, audio_id = _setup_track(client)
        saved = client.put(
            f"/api/tracks/{track_id}/edl",
            json={
                "schema_version": 1,
                "edl_id": "edl-motion-test",
                "track_id": track_id,
                "fps": 30,
                "resolution": [1080, 1920],
                "duration_sec": 12.0,
                "fragment": {"start": 0.0, "end": 12.0},
                "audio": {"asset_id": audio_id, "in": 0.0, "out": 12.0},
                "video_tracks": [{"name": "main", "segments": []}],
            },
        )
        assert saved.status_code == 200, saved.text

        for _ in range(2):
            started = client.post(
                f"/api/tracks/{track_id}/motion/render-overlay",
                json={"format": "webm", "attach_to_timeline": True},
            )
            assert started.status_code == 202, started.text
            job = client.get(f"/api/jobs/{started.json()['job_id']}").json()["job"]
            assert job["status"] == "done", job
            assert job["result"]["attached_to_timeline"] is True

        bundle = client.get(f"/api/tracks/{track_id}/edl").json()
        overlays = [
            track
            for track in bundle["edl"]["video_tracks"]
            if track["name"] == "motion_overlay"
        ]
        assert len(overlays) == 1
        segment = overlays[0]["segments"][0]
        assert segment["asset_id"] == job["result"]["overlay_asset_id"]
        assert segment["timeline_start"] == 0.0
        assert segment["timeline_end"] == 12.0
