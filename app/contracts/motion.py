from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from app.contracts.base import ACFModel


class MotionScene(ACFModel):
    """A single parameterized motion-graphics scene (for Remotion or another renderer)."""

    id: str = Field(min_length=1)
    template: Literal[
        "title_card",
        "lyric_line",
        "progress_bar",
        "beat_pulse",
        "lower_third",
        "outro_card",
    ]
    start_sec: float = Field(ge=0)
    end_sec: float = Field(gt=0)
    text: str | None = Field(default=None, max_length=500)
    data: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_range(self) -> "MotionScene":
        if self.end_sec <= self.start_sec:
            raise ValueError("end_sec must be greater than start_sec")
        return self


class MotionRenderInput(ACFModel):
    """Deterministic input bundle for a motion renderer (e.g. Remotion).

    This is not a rendered artifact; it is a portable JSON contract that can be
    consumed by a parameterized Remotion project or another motion renderer.
    """

    schema_version: int = Field(default=1, ge=1)
    track_id: str = Field(min_length=1)
    title: str | None = None
    artist: str | None = None
    duration_sec: float = Field(gt=0)
    fps: int = Field(default=30, ge=1, le=120)
    resolution: tuple[int, int] = Field(default=(1080, 1920))
    mood: str | None = None
    palette: list[str] = Field(default_factory=list)
    audio_asset_id: str | None = None
    lyrics: list[dict[str, Any]] = Field(default_factory=list)
    beats: list[float] = Field(default_factory=list)
    sections: list[dict[str, Any]] = Field(default_factory=list)
    promo: dict[str, Any] | None = None
    scenes: list[MotionScene] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate(self) -> "MotionRenderInput":
        w, h = self.resolution
        if w < 2 or h < 2:
            raise ValueError("resolution must be >= 2x2")
        for beat in self.beats:
            if beat < 0 or beat > self.duration_sec + 1e-6:
                raise ValueError("beat must be inside [0, duration_sec]")
        for i, scene in enumerate(self.scenes):
            if scene.start_sec > self.duration_sec + 1e-6:
                raise ValueError(f"scene[{i}] starts after duration")
            if scene.end_sec > self.duration_sec + 1.0:
                raise ValueError(f"scene[{i}] ends after duration")
        return self
