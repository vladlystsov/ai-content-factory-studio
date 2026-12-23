from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings

SETTINGS_SCHEMA_VERSION = 1
SETTINGS_FILE_NAME = "settings.local.json"

RenderEncoder = Literal["auto", "nvenc", "libx264"]
LlmProvider = Literal["none", "ollama", "groq"]
ContentLanguage = Literal["auto", "ru", "en"]

OVERRIDABLE_KEYS = (
    "render_encoder",
    "qa_strict",
    "llm_provider",
    "llm_model",
    "ollama_url",
    "content_language",
)

_BASELINES: dict[int, dict[str, Any]] = {}


class SettingsOverrides(BaseModel):
    """Values stored locally in `workspace/settings.local.json`."""

    model_config = ConfigDict(extra="forbid")

    render_encoder: RenderEncoder | None = None
    qa_strict: bool | None = None
    llm_provider: LlmProvider | None = None
    llm_model: str | None = Field(default=None, min_length=1, max_length=120)
    ollama_url: str | None = Field(default=None, min_length=8, max_length=300)
    content_language: ContentLanguage | None = None

    @field_validator("ollama_url")
    @classmethod
    def _validate_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError("ollama_url must start with http:// or https://")
        return value


class SettingsUpdate(BaseModel):
    """Partial update: an omitted field is unchanged, an explicit null resets it."""

    model_config = ConfigDict(extra="forbid")

    render_encoder: RenderEncoder | None = None
    qa_strict: bool | None = None
    llm_provider: LlmProvider | None = None
    llm_model: str | None = Field(default=None, min_length=1, max_length=120)
    ollama_url: str | None = Field(default=None, min_length=8, max_length=300)
    content_language: ContentLanguage | None = None

    @field_validator("ollama_url")
    @classmethod
    def _validate_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError("ollama_url must start with http:// or https://")
        return value


def settings_file(settings: Settings) -> Path:
    return settings.workspace_root / SETTINGS_FILE_NAME


def _baseline(settings: Settings) -> dict[str, Any]:
    key = id(settings)
    if key not in _BASELINES:
        _BASELINES[key] = {name: getattr(settings, name) for name in OVERRIDABLE_KEYS}
    return _BASELINES[key]


def read_overrides(settings: Settings) -> dict[str, Any]:
    path = settings_file(settings)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    overrides = raw.get("overrides") if isinstance(raw, dict) else None
    if not isinstance(overrides, dict):
        return {}
    try:
        model = SettingsOverrides.model_validate(overrides)
    except ValueError:
        return {}
    return model.model_dump(exclude_none=True)


def apply_overrides(settings: Settings) -> dict[str, Any]:
    """Apply persisted overrides on top of the environment-derived settings."""
    overrides = read_overrides(settings)
    baseline = _baseline(settings)
    for name in OVERRIDABLE_KEYS:
        setattr(settings, name, overrides.get(name, baseline[name]))
    return overrides


def save_overrides(settings: Settings, overrides: dict[str, Any]) -> dict[str, Any]:
    validated = SettingsOverrides.model_validate(overrides).model_dump(exclude_none=True)
    path = settings_file(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SETTINGS_SCHEMA_VERSION,
        "updated_at": datetime.now(UTC).isoformat(),
        "overrides": validated,
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    apply_overrides(settings)
    return validated


def update_overrides(settings: Settings, body: SettingsUpdate) -> dict[str, Any]:
    merged = read_overrides(settings)
    for name in body.model_fields_set:
        value = getattr(body, name)
        if value is None:
            merged.pop(name, None)
        else:
            merged[name] = value
    return save_overrides(settings, merged)


def reset_overrides(settings: Settings) -> dict[str, Any]:
    return save_overrides(settings, {})


def effective_settings(settings: Settings) -> dict[str, Any]:
    overrides = read_overrides(settings)
    baseline = _baseline(settings)
    values = {name: getattr(settings, name) for name in OVERRIDABLE_KEYS}
    return {
        "schema_version": SETTINGS_SCHEMA_VERSION,
        "workspace_root": str(settings.workspace_root),
        "env": settings.env,
        "host": settings.host,
        "port": settings.port,
        "effective": values,
        "overrides": overrides,
        "sources": {
            name: ("override" if name in overrides else "env") for name in OVERRIDABLE_KEYS
        },
        "baseline": baseline,
        "capabilities": {
            "google_configured": settings.google_configured,
            "telegram_configured": bool(settings.telegram_bot_token and settings.telegram_chat_id),
            "local_mode_enabled": settings.local_mode_enabled,
            "drive_scope": settings.drive_scope,
            "drive_root_folder": settings.drive_root_folder,
            "genre_classifier": settings.genre_classifier,
            "llm_provider": settings.llm_provider,
            "content_language": settings.content_language,
            "freesound_configured": bool(settings.freesound_api_key),
            "jamendo_configured": bool(settings.jamendo_client_id),
            "google_fonts_configured": bool(settings.google_fonts_api_key),
            "comfyui_configured": bool(settings.comfyui_base_url),
            "asset_manifest_configured": bool(settings.asset_manifest_url),
        },
        "settings_file": str(settings_file(settings)),
    }
