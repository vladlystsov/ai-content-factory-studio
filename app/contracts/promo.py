from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.contracts.base import SCHEMA_VERSION, ACFModel


class MomentAnalysis(ACFModel):
    section: str
    mood: str
    energy: float = Field(ge=0, le=1)
    hook_line: str


class PromoValidation(ACFModel):
    schema_check: Literal["pass", "fail"] = Field(default="pass", alias="schema")
    rules: Literal["pass", "fail"] = "pass"
    critic: Literal["pass", "fail"] = "pass"


class PromoPlan(ACFModel):
    schema_version: int = SCHEMA_VERSION
    track_id: str
    video_hook: str = Field(min_length=1)
    post_caption: str = Field(min_length=1)
    filming_idea: str = Field(min_length=1)
    promo_strategy: list[str] = Field(min_length=1)
    moment_analysis: MomentAnalysis | None = None
    validation: PromoValidation = Field(default_factory=PromoValidation)
