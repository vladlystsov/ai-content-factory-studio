from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from app.contracts.base import SCHEMA_VERSION, ACFModel, QaStatus


class RenderAudioRef(ACFModel):
    asset_id: str
    in_sec: float = Field(alias="in", ge=0)
    out_sec: float = Field(alias="out", gt=0)

    @model_validator(mode="after")
    def _validate_range(self) -> RenderAudioRef:
        if self.out_sec <= self.in_sec:
            raise ValueError("audio out must be greater than in")
        return self


class RenderSegment(ACFModel):
    index: int = Field(ge=1)
    asset_id: str
    in_sec: float = Field(alias="in", ge=0)
    out_sec: float = Field(alias="out", gt=0)
    frames: int = Field(gt=0)
    timeline_start_frame: int = Field(ge=0)
    timeline_end_frame: int = Field(gt=0)

    @model_validator(mode="after")
    def _validate_segment(self) -> RenderSegment:
        if self.timeline_end_frame - self.timeline_start_frame != self.frames:
            raise ValueError("segment frames must equal timeline_end_frame - timeline_start_frame")
        if self.out_sec <= self.in_sec:
            raise ValueError("segment out must be greater than in")
        return self


class RenderSubtitlesRef(ACFModel):
    ass_sha256: str | None = None


class RenderManifest(ACFModel):
    schema_version: int = SCHEMA_VERSION
    job_id: str
    variant: int = Field(ge=1)
    fps: int = Field(ge=1, le=120)
    resolution: tuple[int, int]
    duration_frames: int = Field(gt=0)
    duration_sec: float = Field(gt=0)
    encoder: str
    cuts_frames: list[int] = Field(min_length=2)
    cuts_sec: list[float] = Field(min_length=2)
    segments: list[RenderSegment] = Field(min_length=1)
    audio: RenderAudioRef
    subtitles: RenderSubtitlesRef = Field(default_factory=RenderSubtitlesRef)
    models: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_manifest(self) -> RenderManifest:
        if len(self.cuts_frames) != len(self.cuts_sec):
            raise ValueError("cuts_frames and cuts_sec must have the same length")
        if self.cuts_frames[0] != 0 or self.cuts_frames[-1] != self.duration_frames:
            raise ValueError("cuts_frames must start at 0 and end at duration_frames")
        if any(b <= a for a, b in zip(self.cuts_frames, self.cuts_frames[1:], strict=False)):
            raise ValueError("cuts_frames must be strictly increasing")
        if abs(self.duration_frames / self.fps - self.duration_sec) > 1e-3:
            raise ValueError("duration_sec must equal duration_frames / fps")

        total_frames = sum(segment.frames for segment in self.segments)
        if total_frames != self.duration_frames:
            raise ValueError("sum of segment frames must equal duration_frames")

        expected_start = 0
        for segment in self.segments:
            if segment.timeline_start_frame != expected_start:
                raise ValueError("segments must be contiguous on the timeline")
            expected_start = segment.timeline_end_frame
        if expected_start != self.duration_frames:
            raise ValueError("segments must cover the whole timeline")
        return self


class QaCheck(ACFModel):
    id: str = Field(min_length=1)
    status: QaStatus
    metric: Any = None
    expected: Any = None
    threshold: Any = None
    message: str | None = None


class QaReport(ACFModel):
    schema_version: int = SCHEMA_VERSION
    job_id: str
    variant: int = Field(ge=1)
    status: QaStatus
    score: float = Field(ge=0, le=1)
    checks: list[QaCheck] = Field(default_factory=list)
    llm_review: dict[str, Any] | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_status(self) -> QaReport:
        statuses = {check.status for check in self.checks}
        if self.status == QaStatus.PASS and (QaStatus.FAIL in statuses or QaStatus.WARN in statuses):
            raise ValueError("pass report cannot contain warn/fail checks")
        if self.status == QaStatus.WARN and QaStatus.FAIL in statuses:
            raise ValueError("warn report cannot contain fail checks")
        if self.status == QaStatus.FAIL and QaStatus.FAIL not in statuses:
            raise ValueError("fail report must contain at least one fail check")
        return self
