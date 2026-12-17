from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(workspace_root=tmp_path / "workspace", env="test")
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
    assert {"runtime.python", "media.ffmpeg", "media.ffprobe", "gpu.nvidia", "storage.workspace"} <= ids
    assert payload["status"] in {"ok", "warn", "error"}
    assert (tmp_path / "workspace").is_dir()


def test_meta(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get("/api/meta")

    assert response.status_code == 200
    payload = response.json()
    assert payload["milestone"] == "M1"
    milestones = {item["id"]: item["status"] for item in payload["milestones"]}
    assert milestones["M0"] == "done"
    assert milestones["M1"] == "in_progress"
    assert milestones["M2"] == "planned"
