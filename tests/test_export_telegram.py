from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.render.service import RenderService
from tests.helpers import fake_client


def test_telegram_export_requires_config(monkeypatch: Any, tmp_path: Path) -> None:
    workspace = tmp_path / "w"
    video = tmp_path / "variant_1.mp4"
    video.write_bytes(b"fake-mp4")

    monkeypatch.setattr(RenderService, "get_render_report", lambda self, **kw: {"qa": {"status": "pass"}})
    monkeypatch.setattr(RenderService, "get_render_file_path", lambda self, **kw: video)
    monkeypatch.setattr(
        RenderService,
        "_resolve_render_job",
        lambda self, workspace, job_id: (SimpleNamespace(id=job_id, payload_json={}), SimpleNamespace(id="p1")),
    )

    with fake_client(workspace, jobs_inline=True) as (client, _oauth, _drive):
        login = client.post("/api/auth/local")
        assert login.status_code == 200
        response = client.post("/api/renders/job-1/export/telegram", params={"variant": 1})
        assert response.status_code == 400
        assert response.json()["detail"]["code"] == "invalid_render"


def test_telegram_export_sends_video(monkeypatch: Any, tmp_path: Path) -> None:
    workspace = tmp_path / "w"
    video = tmp_path / "variant_1.mp4"
    video.write_bytes(b"fake-mp4")

    def fake_report(self, **kwargs):  # type: ignore[no-untyped-def]
        return {"qa": {"status": "pass"}, "manifest": {"job_id": kwargs["job_id"]}}

    def fake_path(self, **kwargs):  # type: ignore[no-untyped-def]
        return video

    def fake_resolve(self, workspace, job_id):  # type: ignore[no-untyped-def]
        project = SimpleNamespace(id="p1", drive_folder_id=None)
        job = SimpleNamespace(id=job_id, project_id="p1", payload_json={"track_id": ""})
        return job, project

    monkeypatch.setattr(RenderService, "get_render_report", fake_report)
    monkeypatch.setattr(RenderService, "get_render_file_path", fake_path)
    monkeypatch.setattr(RenderService, "_resolve_render_job", fake_resolve)

    sent: dict[str, Any] = {}

    class FakeResponse:
        status_code = 200

        def json(self):  # type: ignore[no-untyped-def]
            return {"ok": True, "result": {"message_id": 123}}

    def fake_post(url, data=None, files=None, timeout=None):  # type: ignore[no-untyped-def]
        sent["url"] = url
        sent["data"] = data
        sent["files"] = files
        sent["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("app.export.telegram.httpx.post", fake_post)

    with fake_client(
        workspace,
        jobs_inline=True,
        telegram_bot_token="test-token",
        telegram_chat_id="123456",
    ) as (client, _oauth, _drive):
        login = client.post("/api/auth/local")
        assert login.status_code == 200
        response = client.post("/api/renders/job-1/export/telegram", params={"variant": 1})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True
        assert body["message_id"] == 123
        assert body["chat_id"] == "123456"
        assert sent["url"] == "https://api.telegram.org/bottest-token/sendVideo"
        assert sent["data"]["chat_id"] == "123456"
        assert "ACF render job-1 v1" in sent["data"]["caption"]


def test_telegram_export_blocked_by_qa_strict(monkeypatch: Any, tmp_path: Path) -> None:
    workspace = tmp_path / "w"

    def fake_report(self, **kwargs):  # type: ignore[no-untyped-def]
        return {"qa": {"status": "fail"}, "manifest": {"job_id": kwargs["job_id"]}}

    monkeypatch.setattr(RenderService, "get_render_report", fake_report)

    with fake_client(
        workspace,
        jobs_inline=True,
        telegram_bot_token="test-token",
        telegram_chat_id="123456",
    ) as (client, _oauth, _drive):
        login = client.post("/api/auth/local")
        assert login.status_code == 200
        response = client.post(
            "/api/renders/job-1/export/telegram",
            params={"variant": 1, "strict": "true"},
        )
        assert response.status_code == 400
        assert response.json()["detail"]["code"] == "invalid_render"
