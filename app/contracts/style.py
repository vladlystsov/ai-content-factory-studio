from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.contracts.base import ACFModel

HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


class SubtitleStyle(ACFModel):
    font_family: str = Field(default="Inter", min_length=1, max_length=120)
    font_size: int = Field(default=64, ge=8, le=256)
    color: str = "#FFFFFF"
    outline_color: str = "#000000"
    outline_width: float = Field(default=4.0, ge=0, le=32)
    shadow: float = Field(default=0.0, ge=0, le=16)
    box: bool = False
    letter_spacing: float = Field(default=0.0, ge=-10, le=40)
    safe_top: int = Field(default=250, ge=0, le=1920)
    safe_bottom: int = Field(default=350, ge=0, le=1920)
    animation: Literal["none", "fade", "pop", "slide"] = "fade"
    karaoke: bool = False

    @field_validator("color", "outline_color")
    @classmethod
    def _validate_color(cls, value: str) -> str:
        if not HEX_COLOR.match(value):
            raise ValueError("color must be a #RRGGBB hex value")
        return value.upper()

    @model_validator(mode="after")
    def _validate_safe_zones(self) -> SubtitleStyle:
        if self.safe_top + self.safe_bottom >= 1920:
            raise ValueError("safe zones must leave a visible area")
        return self


class StylePreset(ACFModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["hook", "lyrics", "caption"]
    config: SubtitleStyle = Field(default_factory=SubtitleStyle)
    builtin: bool = False


class StylePresetCreate(ACFModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["hook", "lyrics", "caption"]
    config: SubtitleStyle = Field(default_factory=SubtitleStyle)


class FontItem(ACFModel):
    id: str = Field(min_length=1)
    family: str = Field(min_length=1, max_length=120)
    style: str = "Regular"
    weight: int = Field(default=400, ge=100, le=900)
    has_cyrillic: bool
    license: str = "custom"
    source: Literal["bundled", "user"] = "user"
    url: str | None = None
