from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from app.media.tools import find_ffmpeg_tool
from tests.fakes import FakeDrive, FakeOAuth
from tests.helpers import fake_client, login_google

FIXTURES = Path(__file__).parent / "fixtures"
CLIPS = FIXTURES / "clips"
CLIENT_CREDS = {
    "google_client_id": "cid",
    "google_client_secret": "secret",
}


def _ffmpeg_available() -> bool:
    ffmpeg = find_ffmpeg_tool("ffmpeg", None)
    if ffmpeg is None:
        return False
    try:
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


def _rpc(
    client: Any,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    req_id: int = 1,
) -> dict[str, Any]:
    response = client.post(
        "/api/mcp/rpc",
        json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _call_tool(client: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return _rpc(client, "tools/call", {"name": name, "arguments": arguments})


def _setup_track(
    client: Any,
    *,
    with_clips: bool,
    name: str = "MCP Pipeline",
) -> tuple[str, str]:
    created = client.post("/api/projects", json={"name": name})
    assert created.status_code == 201, created.text
    project_id = created.json()["project"]["id"]
    if with_clips:
        for clip in ("clip_01.mp4", "clip_02.mp4", "clip_03.mp4"):
            uploaded_clip = client.post(
                f"/api/projects/{project_id}/assets",
                files={"file": (clip, (CLIPS / clip).read_bytes(), "video/mp4")},
            )
            assert uploaded_clip.status_code == 201, uploaded_clip.text
    audio = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": ("clicks.wav", (FIXTURES / "clicks.wav").read_bytes(), "audio/wav")},
    )
    assert audio.status_code == 201, audio.text
    track = client.post(
        f"/api/projects/{project_id}/tracks",
        json={"asset_id": audio.json()["asset"]["id"], "title": "MCP Track", "artist": "ACF"},
    )
    assert track.status_code == 201, track.text
    return project_id, track.json()["track"]["id"]


def test_mcp_tools_list_and_protocol_errors(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        assert client.get("/api/mcp/tools").status_code == 200
        assert client.post(
            "/api/mcp/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        ).status_code == 401

        assert client.post("/api/auth/local").status_code == 200
        listed = client.get("/api/mcp/tools").json()["tools"]
        tools = {tool["name"]: tool for tool in listed}
        assert "tracks.pipeline.quick_create" in tools
        assert "jobs.get" in tools
        quick = tools["tracks.pipeline.quick_create"]["inputSchema"]
        assert quick["required"] == ["track_id"]
        assert quick["properties"]["output_mode"]["enum"] == ["video_audio", "audio_only", "both"]
        assert tools["tracks.render.start"]["inputSchema"]["properties"]["output_mode"]["enum"] == [
            "video_audio",
            "audio_only",
            "both",
        ]
        assert quick["properties"]["render"]["type"] == "boolean"

        rpc_list = _rpc(client, "tools/list")
        assert rpc_list["jsonrpc"] == "2.0"
        assert rpc_list["id"] == 1
        assert [tool["name"] for tool in rpc_list["result"]["tools"]] == [
            tool["name"] for tool in listed
        ]

        unknown_method = _rpc(client, "tools/unknown")
        assert unknown_method["error"]["code"] == -32601
        unknown_tool = _call_tool(client, "tracks.missing", {})
        assert unknown_tool["error"]["code"] == -32601
        missing_arg = _call_tool(client, "tracks.pipeline.quick_create", {})
        assert missing_arg["error"]["code"] == -32602
        assert "track_id" in missing_arg["error"]["message"]

        missing_job = _call_tool(client, "jobs.get", {"job_id": "missing"})
        assert missing_job["error"]["code"] == 404
        missing_track = _call_tool(
            client, "tracks.pipeline.quick_create", {"track_id": "missing", "transcribe": False}
        )
        assert missing_track["error"]["code"] == -32000

        project_id, track_id = _setup_track(client, with_clips=False)
        failed = _call_tool(
            client,
            "tracks.pipeline.quick_create",
            {
                "track_id": track_id,
                "transcribe": False,
                "background_mode": "footage",
                "render": False,
            },
        )
        assert "result" in failed, failed
        payload = failed["result"]["content"][0]["json"]
        assert payload["job_id"] == payload["job"]["id"]
        job = payload["job"]
        assert job["type"] == "quick_pipeline"
        assert job["project_id"] == project_id
        assert job["status"] == "failed"
        assert job["payload"]["transcribe"] is False
        assert job["payload"]["render"] is False
        assert job["payload"]["background_mode"] == "footage"

        fetched = _call_tool(client, "jobs.get", {"job_id": job["id"]})
        assert fetched["result"]["content"][0]["json"]["job"]["id"] == job["id"]


@pytest.mark.skipif(not _ffmpeg_available(), reason="ffmpeg is required for pipeline test")
def test_quick_pipeline_via_mcp_plans_and_renders() -> None:
    workspace = Path(tempfile.mkdtemp(prefix="acfm_"))
    try:
        with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
            assert client.post("/api/auth/local").status_code == 200
            _project_id, track_id = _setup_track(client, with_clips=True)

            response = _call_tool(
                client,
                "tracks.pipeline.quick_create",
                {
                    "track_id": track_id,
                    "transcribe": False,
                    "background_mode": "footage",
                    "render": True,
                    "output_mode": "video_audio",
                    "quality": "preview",
                },
            )
            assert "result" in response, response
            job = response["result"]["content"][0]["json"]["job"]
            assert job["status"] == "done", job
            assert job["type"] == "quick_pipeline"
            assert job["progress"] == 1.0
            result = job["result"]
            assert result["track_id"] == track_id
            assert result["steps"] == ["footage_plan", "render"]
            assert result["plan"]["segments"] >= 1
            variants = result["render"]["variants"]
            assert len(variants) == 1
            variant = variants[0]
            assert variant["variant"] == 1
            assert variant["qa_status"] in {"pass", "warn", "fail"}
            assert variant["video_path"].endswith("variant_1.mp4")

            user_id = client.get("/api/me").json()["user"]["id"]
            render_file = (
                workspace / user_id / "projects" / job["project_id"] / variant["video_path"]
            )
            assert render_file.is_file()
            assert render_file.stat().st_size > 1000
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


@pytest.mark.skipif(not _ffmpeg_available(), reason="ffmpeg is required for pipeline test")
def test_quick_pipeline_audio_only_and_drive_export() -> None:
    workspace = Path(tempfile.mkdtemp(prefix="acfd_"))
    try:
        oauth = FakeOAuth()
        drive = FakeDrive()
        with fake_client(
            workspace, oauth=oauth, drive=drive, jobs_inline=True, **CLIENT_CREDS
        ) as (client, _oauth, _drive):
            login_google(client, oauth)
            project_id, track_id = _setup_track(client, with_clips=True, name="Drive Flow")
            project = client.get(f"/api/projects/{project_id}").json()
            assert project["project"]["drive_folder_id"]

            response = _call_tool(
                client,
                "tracks.pipeline.quick_create",
                {
                    "track_id": track_id,
                    "transcribe": False,
                    "background_mode": "footage",
                    "render": True,
                    "output_mode": "both",
                    "export_drive": True,
                    "qa_strict": False,
                },
            )
            assert "result" in response, response
            job = response["result"]["content"][0]["json"]["job"]
            assert job["status"] == "done", job
            result = job["result"]
            assert result["steps"] == ["footage_plan", "render", "export_drive"]
            variant = result["render"]["variants"][0]
            assert variant["audio_path"] and variant["audio_path"].endswith(".m4a")
            exported = result["export_drive"]
            assert exported["job_id"] == job["id"]
            assert exported["variant"] == 1
            uploaded_names = {item["name"] for item in exported["uploaded"]}
            assert any(name.endswith(".mp4") for name in uploaded_names)
            assert any(name.endswith(".m4a") for name in uploaded_names)
            folder = drive.files[exported["drive_folder_id"]]
            children = drive.children(folder.id)
            renders = [item for item in children if item.name == "renders"]
            assert renders

            separate = _call_tool(
                client,
                "tracks.pipeline.quick_create",
                {
                    "track_id": track_id,
                    "transcribe": False,
                    "background_mode": "footage",
                    "render": True,
                    "output_mode": "audio_only",
                },
            )
            assert "result" in separate, separate
            audio_job = separate["result"]["content"][0]["json"]["job"]
            assert audio_job["status"] == "done", audio_job.get("error")
            audio_variant = audio_job["result"]["render"]["variants"][0]
            assert audio_variant["audio_path"].endswith(".m4a")
            assert not audio_variant["video_path"]
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
