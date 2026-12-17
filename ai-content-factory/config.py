from __future__ import annotations

import logging
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class TrackCategory(str, Enum):
    BEATS = "beats"
    FIRST_VOCAL = "first_vocal"
    RELEASES = "releases"


# Folder names inside BASE_SYNC_DIR
FOLDER_VIDEO_POOL = "00_Video_Pool"
FOLDER_BEATS = "01_Beats"
FOLDER_FIRST_VOCAL = "02_First_Vocal"
FOLDER_RELEASES = "03_Releases"
FOLDER_OUTPUT = "04_Output"

CATEGORY_FOLDERS: dict[TrackCategory, str] = {
    TrackCategory.BEATS: FOLDER_BEATS,
    TrackCategory.FIRST_VOCAL: FOLDER_FIRST_VOCAL,
    TrackCategory.RELEASES: FOLDER_RELEASES,
}

FOLDER_TO_CATEGORY: dict[str, TrackCategory] = {v: k for k, v in CATEGORY_FOLDERS.items()}

AUDIO_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}

# Temporary / partial download extensions to ignore
IGNORED_EXTENSIONS = {".tmp", ".part", ".crdownload", ".partial", ".download"}
IGNORED_PREFIXES = (".", "~$")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Paths
    base_sync_dir: Path = Field(default=Path("./sync_data"), alias="BASE_SYNC_DIR")
    temp_dir: Path | None = Field(default=None, alias="TEMP_DIR")

    # LLM
    llm_provider: Literal["ollama", "groq"] = Field(default="ollama", alias="LLM_PROVIDER")
    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="qwen2.5:14b", alias="OLLAMA_MODEL")
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_model: str = Field(default="llama-3.3-70b-versatile", alias="GROQ_MODEL")

    # Telegram
    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", alias="TELEGRAM_CHAT_ID")

    # Whisper
    whisper_model: str = Field(default="large-v3", alias="WHISPER_MODEL")
    whisper_compute_type: str = Field(default="float16", alias="WHISPER_COMPUTE_TYPE")
    whisper_device: str = Field(default="auto", alias="WHISPER_DEVICE")

    # Rendering
    video_encoder: Literal["auto", "h264_nvenc", "libx264"] = Field(
        default="auto", alias="VIDEO_ENCODER"
    )
    output_fps: int = Field(default=30, alias="OUTPUT_FPS")

    # Processing
    variants_per_track: int = Field(default=2, alias="VARIANTS_PER_TRACK")
    clip_min_seconds: int = Field(default=15, alias="CLIP_MIN_SECONDS")
    clip_max_seconds: int = Field(default=20, alias="CLIP_MAX_SECONDS")
    clip_target_seconds: int = Field(default=18, alias="CLIP_TARGET_SECONDS")

    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    @field_validator("base_sync_dir", mode="before")
    @classmethod
    def _expand_path(cls, v: object) -> Path:
        return Path(str(v)).expanduser()

    @field_validator("temp_dir", mode="before")
    @classmethod
    def _expand_temp(cls, v: object) -> Path | None:
        if v is None or str(v).strip() == "":
            return None
        return Path(str(v)).expanduser()

    @field_validator("output_fps")
    @classmethod
    def _check_fps(cls, v: int) -> int:
        if v not in (24, 25, 30, 60):
            raise ValueError("OUTPUT_FPS must be one of: 24, 25, 30, 60")
        return v

    @field_validator("variants_per_track")
    @classmethod
    def _check_variants(cls, v: int) -> int:
        if v < 1 or v > 10:
            raise ValueError("VARIANTS_PER_TRACK must be between 1 and 10")
        return v

    @property
    def video_pool_dir(self) -> Path:
        return self.base_sync_dir / FOLDER_VIDEO_POOL

    @property
    def beats_dir(self) -> Path:
        return self.base_sync_dir / FOLDER_BEATS

    @property
    def first_vocal_dir(self) -> Path:
        return self.base_sync_dir / FOLDER_FIRST_VOCAL

    @property
    def releases_dir(self) -> Path:
        return self.base_sync_dir / FOLDER_RELEASES

    @property
    def output_dir(self) -> Path:
        return self.base_sync_dir / FOLDER_OUTPUT

    def input_dirs(self) -> dict[TrackCategory, Path]:
        return {cat: self.base_sync_dir / folder for cat, folder in CATEGORY_FOLDERS.items()}

    def ensure_directories(self) -> None:
        """Create required cloud folder structure if missing."""
        dirs = [
            self.video_pool_dir,
            self.beats_dir,
            self.first_vocal_dir,
            self.releases_dir,
            self.output_dir,
        ]
        for d in dirs:
            d.mkdir(parents=True, exist_ok=True)
        if self.temp_dir:
            self.temp_dir.mkdir(parents=True, exist_ok=True)

    def category_for_path(self, path: Path) -> TrackCategory | None:
        """Determine track category by checking which input folder the file lives in."""
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        for cat, folder in CATEGORY_FOLDERS.items():
            base = (self.base_sync_dir / folder).resolve()
            try:
                resolved.relative_to(base)
                return cat
            except ValueError:
                continue
        # Fallback: match by parent folder name
        parent_name = path.parent.name
        return FOLDER_TO_CATEGORY.get(parent_name)

    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


settings = Settings()
