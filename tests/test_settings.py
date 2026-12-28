from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from tests.helpers import fake_client


def _login(client) -> dict:
    response = client.post("/api/auth/local")
    assert response.status_code == 200, response.text
    return response.json()


def test_settings_require_auth(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws") as (client, _oauth, _drive):
        assert client.get("/api/settings/effective").status_code == 401
        assert client.put("/api/settings", json={"qa_strict": True}).status_code == 401
        assert client.get("/api/settings/logs").status_code == 401
        assert client.get("/api/settings/logs/export").status_code == 401


def test_effective_settings_reports_media_capabilities_without_secrets(
    tmp_path: Path,
) -> None:
    with fake_client(
        tmp_path / "ws",
        freesound_api_key="fs-secret",
        jamendo_client_id=None,
        google_fonts_api_key="fonts-secret",
        asset_manifest_url="https://library.test/manifest.json",
        comfyui_base_url=None,
    ) as (client, _oauth, _drive):
        _login(client)
        response = client.get("/api/settings/effective")
        assert response.status_code == 200, response.text
        body = response.json()
        caps = body["capabilities"]
        assert caps["freesound_configured"] is True
        assert caps["jamendo_configured"] is False
        assert caps["google_fonts_configured"] is True
        assert caps["asset_manifest_configured"] is True
        assert caps["comfyui_configured"] is False
        serialized = json.dumps(body)
        assert "fs-secret" not in serialized
        assert "fonts-secret" not in serialized


def test_settings_overrides_apply_and_reset(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(
        workspace,
        llm_provider="none",
        render_encoder="auto",
        qa_strict=False,
        content_language="auto",
    ) as (client, _oauth, _drive):
        _login(client)
        effective = client.get("/api/settings/effective")
        assert effective.status_code == 200, effective.text
        body = effective.json()
        assert body["effective"]["render_encoder"] == "auto"
        assert body["effective"]["qa_strict"] is False
        assert body["effective"]["content_language"] == "auto"
        assert body["sources"]["render_encoder"] == "env"
        # Never leak secrets in the settings payload.
        serialized = json.dumps(body)
        assert "telegram_bot_token" not in serialized
        assert "groq_api_key" not in serialized

        updated = client.put(
            "/api/settings",
            json={
                "render_encoder": "libx264",
                "qa_strict": True,
                "llm_provider": "ollama",
                "llm_model": "qwen2.5:7b",
                "ollama_url": "http://127.0.0.1:11434/",
                "content_language": "ru",
            },
        )
        assert updated.status_code == 200, updated.text
        body = updated.json()
        assert body["effective"]["render_encoder"] == "libx264"
        assert body["effective"]["qa_strict"] is True
        assert body["effective"]["llm_provider"] == "ollama"
        assert body["effective"]["llm_model"] == "qwen2.5:7b"
        assert body["effective"]["ollama_url"] == "http://127.0.0.1:11434"
        assert body["effective"]["content_language"] == "ru"
        assert body["sources"]["render_encoder"] == "override"
        assert body["sources"]["qa_strict"] == "override"
        assert body["baseline"]["render_encoder"] == "auto"
        settings = client.app.state.settings
        assert settings.render_encoder == "libx264"
        assert settings.qa_strict is True
        settings_file = workspace / "settings.local.json"
        assert settings_file.is_file()
        stored = json.loads(settings_file.read_text(encoding="utf-8"))
        assert stored["overrides"]["content_language"] == "ru"

        # Explicit null resets a single field back to its environment baseline.
        partial = client.put("/api/settings", json={"qa_strict": None})
        assert partial.status_code == 200, partial.text
        body = partial.json()
        assert body["effective"]["qa_strict"] is False
        assert "qa_strict" not in body["overrides"]
        assert body["sources"]["qa_strict"] == "env"
        assert body["effective"]["render_encoder"] == "libx264"

        reset = client.post("/api/settings/reset")
        assert reset.status_code == 200, reset.text
        body = reset.json()
        assert body["overrides"] == {}
        assert body["effective"]["render_encoder"] == "auto"
        assert body["effective"]["llm_provider"] == "none"
        assert body["effective"]["content_language"] == "auto"


def test_settings_validation_and_persistence(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace, llm_provider="none", render_encoder="auto") as (
        client,
        _oauth,
        _drive,
    ):
        _login(client)
        bad = client.put("/api/settings", json={"render_encoder": "magic"})
        assert bad.status_code == 422, bad.text
        bad_url = client.put("/api/settings", json={"ollama_url": "ftp://localhost"})
        assert bad_url.status_code == 422, bad_url.text
        unknown = client.put("/api/settings", json={"telegram_bot_token": "x"})
        assert unknown.status_code == 422, unknown.text
        ok = client.put(
            "/api/settings", json={"render_encoder": "nvenc", "qa_strict": True}
        )
        assert ok.status_code == 200, ok.text

    # A fresh app instance over the same workspace picks the overrides up again.
    with fake_client(workspace, llm_provider="none", render_encoder="auto") as (
        client,
        _oauth,
        _drive,
    ):
        settings = client.app.state.settings
        assert settings.render_encoder == "nvenc"
        assert settings.qa_strict is True
        _login(client)
        body = client.get("/api/settings/effective").json()
        assert body["sources"]["render_encoder"] == "override"


def test_cache_management(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(workspace) as (client, _oauth, _drive):
        _login(client)
        cache = workspace / "cache" / "nested"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "blob.bin").write_bytes(b"x" * 1024)
        info = client.get("/api/settings/cache")
        assert info.status_code == 200, info.text
        assert info.json()["size_bytes"] == 1024
        assert info.json()["files"] == 1

        cleared = client.post("/api/settings/cache/clear")
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["freed_bytes"] == 1024
        assert cleared.json()["size_bytes"] == 0
        assert not (workspace / "cache" / "nested").exists()


def test_logs_and_diagnostics_export_without_secrets(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    with fake_client(
        workspace,
        llm_provider="none",
        telegram_bot_token="123456:SUPER_SECRET_TOKEN",
        telegram_chat_id="42",
        groq_api_key="gsk_super_secret",
    ) as (client, _oauth, _drive):
        _login(client)
        assert client.get("/api/diagnostics").status_code == 200
        logs = client.get("/api/settings/logs", params={"lines": 50})
        assert logs.status_code == 200, logs.text
        payload = logs.json()
        assert payload["path"].endswith("acf.log")
        assert any("/api/health" in line or "/api/auth/local" in line for line in payload["lines"])

        export = client.get("/api/settings/logs/export")
        assert export.status_code == 200, export.text
        assert export.headers["content-type"] == "application/zip"
        assert "attachment" in export.headers["content-disposition"]
        raw = export.content
        assert b"SUPER_SECRET_TOKEN" not in raw
        assert b"gsk_super_secret" not in raw
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = set(archive.namelist())
            assert {"diagnostics.json", "settings.json", "logs/acf.log"} <= names
            diagnostics = json.loads(archive.read("diagnostics.json"))
            ids = {check["id"] for check in diagnostics["checks"]}
            # Keep subset stable across env/config variations.
            assert {"render.encoder", "export.telegram", "storage.cache"} <= ids
            settings_payload = json.loads(archive.read("settings.json"))
            assert "overrides" in settings_payload
