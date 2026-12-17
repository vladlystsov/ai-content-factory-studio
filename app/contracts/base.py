from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = 1


class ACFModel(BaseModel):
    """Base model for all portable JSON contracts."""

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        validate_assignment=True,
    )


class QaStatus(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    ANALYZING = "analyzing"
    READY = "ready"
    RENDERING = "rendering"
    DONE = "done"
    ERROR = "error"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AssetKind(StrEnum):
    AUDIO = "audio"
    VIDEO = "video"
    IMAGE = "image"
    FONT = "font"
    RENDER = "render"


class AssetRole(StrEnum):
    SOURCE = "source"
    POOL = "pool"
    FONT = "font"
    OUTPUT = "output"


class AssetStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    MISSING = "missing"
    ERROR = "error"
