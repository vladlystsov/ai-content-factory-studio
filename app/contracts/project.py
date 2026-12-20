from __future__ import annotations

from pathlib import PurePosixPath, PureWindowsPath

from pydantic import Field, field_validator, model_validator

from app.contracts.base import (
    SCHEMA_VERSION,
    ACFModel,
    AssetKind,
    AssetRole,
    AssetStatus,
    ProjectStatus,
    QaStatus,
)


def ensure_relative_path(value: str) -> str:
    """Reject absolute paths, drive letters and traversal in portable manifests."""
    raw = value.strip().replace("\\", "/")
    if not raw:
        raise ValueError("path must not be empty")
    win = PureWindowsPath(value)
    posix = PurePosixPath(raw)
    if win.is_absolute() or win.drive or posix.is_absolute() or ".." in posix.parts:
        raise ValueError(f"path must be relative to the project folder: {value!r}")
    return raw


class AssetRef(ACFModel):
    id: str = Field(min_length=1)
    kind: AssetKind
    role: AssetRole = AssetRole.SOURCE
    path: str
    sha256: str = Field(min_length=1)
    size_bytes: int = Field(ge=0)
    mime: str | None = None
    drive_file_id: str | None = None
    duration_sec: float | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    fps: float | None = Field(default=None, gt=0)
    status: AssetStatus = AssetStatus.PENDING
    meta: dict = Field(default_factory=dict)

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        return ensure_relative_path(value)


class TrackSummary(ACFModel):
    asset_id: str
    title: str = ""
    artist: str = ""
    category: str | None = None
    bpm: float | None = Field(default=None, gt=0)
    key: str | None = None
    genre: str | None = None
    mood: str | None = None
    language: str | None = None
    duration_sec: float = Field(ge=0)


class TrackAnalysisRef(ACFModel):
    """Pointer to the portable `track_analysis.json` for the active track."""

    track_id: str
    path: str
    version: int = Field(default=1, ge=1)
    analysis_version: str | None = None

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        return ensure_relative_path(value)


class LyricsRef(ACFModel):
    document_id: str
    path: str
    lrc_path: str | None = None
    version: int = Field(default=1, ge=1)

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        return ensure_relative_path(value)

    @field_validator("lrc_path")
    @classmethod
    def _validate_lrc_path(cls, value: str | None) -> str | None:
        return ensure_relative_path(value) if value is not None else None


class EdlRef(ACFModel):
    id: str
    path: str
    version: int = Field(default=1, ge=1)

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        return ensure_relative_path(value)


class RenderRef(ACFModel):
    job_id: str
    path: str
    variant: int = Field(default=1, ge=1)
    qa_status: QaStatus | None = None
    video_path: str | None = None
    audio_path: str | None = None

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        return ensure_relative_path(value)

    @field_validator("video_path")
    @classmethod
    def _validate_video_path(cls, value: str | None) -> str | None:
        return ensure_relative_path(value) if value is not None else None

    @field_validator("audio_path")
    @classmethod
    def _validate_audio_path(cls, value: str | None) -> str | None:
        return ensure_relative_path(value) if value is not None else None


class ProjectSettings(ACFModel):
    fps: int = Field(default=30, ge=1, le=120)
    resolution: tuple[int, int] = (1080, 1920)
    default_style_id: str | None = "hook-dark-01"

    @field_validator("resolution")
    @classmethod
    def _validate_resolution(cls, value: tuple[int, int]) -> tuple[int, int]:
        width, height = value
        if width <= 0 or height <= 0:
            raise ValueError("resolution must be positive")
        if width > height:
            raise ValueError("MVP project resolution must be vertical (width < height)")
        return value


class ProjectManifest(ACFModel):
    """Portable `project.json` — the source of truth for moving a project."""

    schema_version: int = SCHEMA_VERSION
    project_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    slug: str = Field(min_length=1, pattern=r"^[a-z0-9][a-z0-9-]*$")
    revision: int = Field(default=0, ge=0)
    device_id: str = Field(min_length=1)
    updated_at: str
    status: ProjectStatus = ProjectStatus.DRAFT
    settings: ProjectSettings = Field(default_factory=ProjectSettings)
    track: TrackSummary | None = None
    analysis: TrackAnalysisRef | None = None
    assets: list[AssetRef] = Field(default_factory=list)
    lyrics: LyricsRef | None = None
    edl: EdlRef | None = None
    renders: list[RenderRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_assets(self) -> ProjectManifest:
        ids = [asset.id for asset in self.assets]
        if len(ids) != len(set(ids)):
            raise ValueError("asset ids must be unique within a project")

        hashes = [asset.sha256 for asset in self.assets if asset.sha256]
        if len(hashes) != len(set(hashes)):
            raise ValueError("asset sha256 values must be unique within a project")
        return self
