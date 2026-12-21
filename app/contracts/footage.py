from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.contracts.base import ACFModel
from app.contracts.edl import EditDecisionList, SubtitleEvent


class FootageAnalysis(ACFModel):
    """Lightweight analysis attached to a video-pool asset.

    Values are normalized to 0..1 so the auto-planner and the storyboard UI can
    rank clips without depending on a specific CV backend yet.
    """

    motion: float = Field(default=0.5, ge=0, le=1)
    brightness: float = Field(default=0.5, ge=0, le=1)
    color: str = Field(default="neutral", min_length=1, max_length=32)
    faces: int = Field(default=0, ge=0)
    stability: float = Field(default=1.0, ge=0, le=1)
    tags: list[str] = Field(default_factory=list)


class FootageItem(ACFModel):
    asset_id: str = Field(min_length=1)
    name: str = ""
    stream_url: str
    thumb_url: str
    duration_sec: float = Field(default=0.0, ge=0)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    fps: float | None = Field(default=None, gt=0)
    analysis: FootageAnalysis | None = None
    analyzed: bool = False
    favorite: bool = False
    excluded: bool = False
    locked: bool = False


class FootagePatch(ACFModel):
    favorite: bool | None = None
    excluded: bool | None = None
    locked: bool | None = None


class FootageAnalyzeRequest(ACFModel):
    asset_ids: list[str] | None = None
    force: bool = True


class FootagePlanRequest(ACFModel):
    variant: int = Field(default=1, ge=1, le=4)
    seed: int | None = None
    keep_locked: bool = True
    duration_limit_sec: float | None = Field(default=None, ge=5.0, le=600.0)
    start_sec: float | None = Field(default=None, ge=0.0)
    start_mode: Literal["start", "chorus", "auto"] = "start"
    allow_fallback_background: bool = False
    background_mode: Literal["auto", "mood", "footage"] = "auto"


class PreviewData(ACFModel):
    edl: EditDecisionList
    subtitle_events: list[SubtitleEvent] = Field(default_factory=list)
    proxy_urls: dict[str, str] = Field(default_factory=dict)
    proxies_ready: bool = False
    audio_url: str
