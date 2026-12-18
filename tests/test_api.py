from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        workspace_root=tmp_path / "workspace",
        env="test",
        llm_provider="none",
        telegram_bot_token=None,
        telegram_chat_id=None,
    )
    return TestClient(create_app(settings))


def test_health(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["schema_version"] == 1
    assert payload["env"] == "test"


def test_diagnostics_creates_workspace_and_reports_checks(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get("/api/diagnostics")

    assert response.status_code == 200
    payload = response.json()
    ids = {check["id"] for check in payload["checks"]}
    assert {
        "runtime.python",
        "media.ffmpeg",
        "media.ffprobe",
        "gpu.nvidia",
        "render.encoder",
        "storage.workspace",
        "storage.cache",
        "llm.provider",
        "export.telegram",
    } <= ids
    assert payload["status"] in {"ok", "warn", "error"}
    assert payload["workspace_root"].endswith("workspace")
    assert (tmp_path / "workspace").is_dir()


def test_meta(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get("/api/meta")

    assert response.status_code == 200
    payload = response.json()
    assert payload["milestone"] == "M6"
    milestones = {item["id"]: item["status"] for item in payload["milestones"]}
    assert milestones["M0"] == "done"
    assert milestones["M1"] == "done"
    assert milestones["M2"] == "done"
    assert milestones["M3"] == "done"
    assert milestones["M4"] == "done"
    assert milestones["M5"] == "done"
    assert milestones["M6"] == "in_progress"
