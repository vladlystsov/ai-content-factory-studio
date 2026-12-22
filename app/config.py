from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _env(name: str) -> AliasChoices:
    """Accept both the documented name (GOOGLE_CLIENT_ID) and the ACF_-prefixed one."""
    return AliasChoices(name, f"ACF_{name}")


class Settings(BaseSettings):
    """Application settings loaded from environment and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="ACF_",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    app_name: str = "AI Content Factory Studio"
    env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    workspace_root: Path = Path("workspace")
    database_url: str | None = None
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    device_id: str | None = None

    # Google OAuth / Drive
    google_client_id: str | None = Field(
        default=None, validation_alias=_env("GOOGLE_CLIENT_ID")
    )
    google_client_secret: str | None = Field(
        default=None, validation_alias=_env("GOOGLE_CLIENT_SECRET")
    )
    google_redirect_uri: str = Field(
        default="http://127.0.0.1:8000/auth/google/callback",
        validation_alias=_env("GOOGLE_REDIRECT_URI"),
    )
    drive_scope: Literal["full", "file"] = Field(
        default="full", validation_alias=_env("DRIVE_SCOPE")
    )
    drive_root_folder: str = Field(
        default="AI Content Factory", validation_alias=_env("DRIVE_ROOT_FOLDER")
    )
    google_authorize_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_token_url: str = "https://oauth2.googleapis.com/token"
    google_userinfo_url: str = "https://openidconnect.googleapis.com/v1/userinfo"
    google_revoke_url: str = "https://oauth2.googleapis.com/revoke"
    drive_api_base: str = "https://www.googleapis.com/drive/v3"
    drive_upload_base: str = "https://www.googleapis.com/upload/drive/v3"
    oauth_timeout_sec: float = 20.0
    resumable_upload_threshold: int = 5 * 1024 * 1024

    # Sessions and local token encryption
    token_encryption_key: str | None = Field(
        default=None, validation_alias=_env("TOKEN_ENCRYPTION_KEY")
    )
    session_ttl_days: int = Field(default=30, ge=1)
    session_cookie_name: str = "acf_session"
    cookie_secure: bool = False
    local_mode_enabled: bool = Field(
        default=True, validation_alias=_env("LOCAL_MODE_ENABLED")
    )

    # M2 import + analysis
    genre_classifier: str = Field(
        default="heuristic", validation_alias=_env("GENRE_CLASSIFIER")
    )

    # Asset library manifest (Concat-inspired manifest + sha256 lazy cache)
    asset_manifest_url: str | None = Field(
        default=None, validation_alias=_env("ASSET_MANIFEST_URL")
    )
    lyrics_transcriber: str = Field(
        default="draft", validation_alias=_env("LYRICS_TRANSCRIBER")
    )
    whisper_model_path: str | None = Field(
        default=None, validation_alias=_env("WHISPER_MODEL_PATH")
    )
    whisper_device: str = Field(default="cpu", validation_alias=_env("WHISPER_DEVICE"))
    whisper_compute_type: str = Field(
        default="int8", validation_alias=_env("WHISPER_COMPUTE_TYPE")
    )
    vosk_model_path: str | None = Field(
        default=None, validation_alias=_env("VOSK_MODEL_PATH")
    )
    max_upload_bytes: int = Field(default=512 * 1024 * 1024, gt=0)
    jobs_inline: bool = False
    job_poll_interval: float = Field(default=0.25, gt=0)

    # M5 render / QA
    render_encoder: str = Field(default="auto", validation_alias=_env("RENDER_ENCODER"))
    qa_strict: bool = Field(default=False, validation_alias=_env("QA_STRICT"))

    # M5 LLM / promo skills
    llm_provider: str = Field(default="none", validation_alias=_env("LLM_PROVIDER"))
    llm_model: str = Field(default="llama3.1:8b", validation_alias=_env("LLM_MODEL"))
    ollama_url: str = Field(default="http://127.0.0.1:11434", validation_alias=_env("OLLAMA_URL"))
    groq_api_key: str | None = Field(default=None, validation_alias=_env("GROQ_API_KEY"))
    llm_timeout_sec: float = Field(default=60.0, gt=0)

    # M5 Telegram export
    telegram_bot_token: str | None = Field(default=None, validation_alias=_env("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str | None = Field(default=None, validation_alias=_env("TELEGRAM_CHAT_ID"))

    # Media/library integrations (optional)
    freesound_api_key: str | None = Field(default=None, validation_alias=_env("FREESOUND_API_KEY"))
    jamendo_client_id: str | None = Field(default=None, validation_alias=_env("JAMENDO_CLIENT_ID"))
    google_fonts_api_key: str | None = Field(default=None, validation_alias=_env("GOOGLE_FONTS_API_KEY"))
    comfyui_base_url: str | None = Field(default=None, validation_alias=_env("COMFYUI_BASE_URL"))

    # M6 packaging / onboarding
    content_language: Literal["auto", "ru", "en"] = Field(
        default="auto", validation_alias=_env("CONTENT_LANGUAGE")
    )
    log_level: str = Field(default="INFO", validation_alias=_env("LOG_LEVEL"))
    log_max_bytes: int = Field(default=2 * 1024 * 1024, gt=0, validation_alias=_env("LOG_MAX_BYTES"))
    log_backups: int = Field(default=3, ge=0, le=20, validation_alias=_env("LOG_BACKUPS"))

    @field_validator(
        "google_client_id",
        "google_client_secret",
        "token_encryption_key",
        "device_id",
        "database_url",
        "groq_api_key",
        "telegram_bot_token",
        "telegram_chat_id",
        "asset_manifest_url",
        "freesound_api_key",
        "jamendo_client_id",
        "google_fonts_api_key",
        "comfyui_base_url",
        mode="before",
    )
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("drive_scope", mode="before")
    @classmethod
    def _normalize_drive_scope(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower() or "full"
        return value

    @field_validator("drive_root_folder", mode="before")
    @classmethod
    def _normalize_root_folder(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or "AI Content Factory"
        return value

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        db_path = (self.workspace_root / "acf.sqlite3").resolve().as_posix()
        return f"sqlite:///{db_path}"

    @property
    def token_key_path(self) -> Path:
        return self.workspace_root / ".token_key"


@lru_cache
def get_settings() -> Settings:
    return Settings()
