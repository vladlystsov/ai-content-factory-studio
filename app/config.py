from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="ACF_",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "AI Content Factory Studio"
    env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    workspace_root: Path = Path("workspace")
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None

    # Google / Drive (used from M1)
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str = "http://127.0.0.1:8000/auth/google/callback"
    drive_scope: str = "full"
    drive_root_folder: str = "AI Content Factory"


@lru_cache
def get_settings() -> Settings:
    return Settings()
