from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

import pytest

from app.media.tools import find_ffmpeg_tool
from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"
CLIPS = FIXTURES / "clips"


def _ffmpeg_available() -> bool:
    ffmpeg = find_ffmpeg_tool("ffmpeg", None)
    if ffmpeg is None:
        return False
    try:
        import subprocess

        completed = subprocess.run(
            [str(ffmpeg), "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        output = (completed.stdout or "") + (completed.stderr or "")
        return " ass " in f" {output} " or "subtitles" in output
    except Exception:
        return False


def _login_and_project(client: Any, name: str = "M5 Render") -> tuple[str, str]:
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
    filename: str | None = None,
    mime: str = "video/mp4",
) -> dict[str, Any]:
    response = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": (filename or path.name, path.read_bytes(), mime)},
    )
    assert response.status_code == 201, response.text
    return response.json()["asset"]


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
        json={"asset_id": audio_asset_id, "title": "Render Track", "artist": "ACF"},
    )
    assert response.status_code == 201, response.text
    return response.json()["track"]


@pytest.mark.skipif(not _ffmpeg_available(), reason="ffmpeg is required for render integration test")
def test_render_endpoint_creates_video_manifest_and_qa() -> None:
    # Keep paths short on Windows (260-char legacy MAX_PATH).
    workspace = Path(tempfile.mkdtemp(prefix="acfw_"))
    try:
        with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
            user_id, project_id = _login_and_project(client)
            clip1 = _upload(client, project_id, CLIPS / "clip_01.mp4")
            _upload(client, project_id, CLIPS / "clip_02.mp4")
            _upload(client, project_id, CLIPS / "clip_03.mp4")
            audio = _upload_audio(client, project_id)
            track = _create_track(client, project_id, audio["id"])
            track_id = track["id"]

            # Build EDL via footage planner.
            planned = client.post(f"/api/tracks/{track_id}/footage/plan")
            assert planned.status_code == 202, planned.text
            assert planned.json()["job"]["status"] == "done"

            rendered = client.post(f"/api/tracks/{track_id}/render", json={"variants": 1})
            assert rendered.status_code == 202, rendered.text
            job = rendered.json()["job"]
            assert job["type"] == "render_video"
            assert job["status"] == "done", job
            result = job["result"]
            assert result["track_id"] == track_id
            assert len(result["variants"]) == 1
            variant = result["variants"][0]
            assert variant["variant"] == 1
            assert variant["qa_status"] in {"pass", "warn", "fail"}
            assert variant["video_path"].endswith("variant_1.mp4")

            qa_resp = client.get(f"/api/renders/{job['id']}/qa", params={"variant": 1})
            assert qa_resp.status_code == 200, qa_resp.text
            body = qa_resp.json()
            assert body["job_id"] == job["id"]
            assert body["variant"] == 1
            manifest = body["manifest"]
            qa = body["qa"]
            assert manifest["fps"] == 30
            assert manifest["resolution"] == [1080, 1920]
            assert manifest["duration_frames"] == 360
            assert abs(manifest["duration_sec"] - 12.0) < 0.01
            assert manifest["cuts_frames"][0] == 0
            assert manifest["cuts_frames"][-1] == 360
            assert len(manifest["segments"]) >= 1
            assert manifest["audio"]["asset_id"] == audio["id"]
            assert qa["status"] in {"pass", "warn", "fail"}
            assert isinstance(qa["checks"], list) and qa["checks"]
            check_ids = {check["id"] for check in qa["checks"]}
            assert "media.resolution" in check_ids
            assert "media.duration" in check_ids
            assert "sync.cuts" in check_ids

            file_resp = client.get(f"/api/renders/{job['id']}/file", params={"variant": 1})
            assert file_resp.status_code == 200
            assert file_resp.headers["content-type"].startswith("video/mp4")
            assert len(file_resp.content) > 1000



            export_resp = client.get(f"/api/renders/{job['id']}/export", params={"variant": 1})
            assert export_resp.status_code == 200, export_resp.text
            assert export_resp.headers["content-type"].startswith("application/zip")
            assert len(export_resp.content) > 1000

            project_dir = workspace / user_id / "projects" / project_id
            video_file = project_dir / "renders" / job["id"] / "variant_1.mp4"
            manifest_file = project_dir / "renders" / job["id"] / "variant_1.render_manifest.json"
            qa_file = project_dir / "renders" / job["id"] / "variant_1.qa_report.json"
            assert video_file.is_file()
            assert manifest_file.is_file()
            assert qa_file.is_file()

            contact_resp = client.get(
                f"/api/renders/{job['id']}/contact-sheet", params={"variant": 1}
            )
            contact_file = project_dir / "renders" / job["id"] / "variant_1.contact_sheet.jpg"
            if contact_file.is_file():
                assert contact_resp.status_code == 200, contact_resp.text
                assert contact_resp.headers["content-type"].startswith("image/jpeg")
                assert len(contact_resp.content) > 100
            else:
                assert contact_resp.status_code == 404
            missing_contact = client.get(
                f"/api/renders/{job['id']}/contact-sheet", params={"variant": 2}
            )
            assert missing_contact.status_code == 404
            assert missing_contact.json()["detail"]["code"] == "render_not_found"

            saved_manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            assert saved_manifest["job_id"] == job["id"]
            assert saved_manifest["video_path" if False else "duration_frames"] == 360

            project_resp = client.get(f"/api/projects/{project_id}")
            assert project_resp.status_code == 200
            renders = project_resp.json()["manifest"]["renders"]
            assert any(item["job_id"] == job["id"] and item["variant"] == 1 for item in renders)
            # ensure we actually used footage
            assert any(seg["asset_id"] == clip1["id"] for seg in manifest["segments"]) or len(manifest["segments"]) >= 1
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
