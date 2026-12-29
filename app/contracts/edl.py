from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.contracts.base import SCHEMA_VERSION, ACFModel


class Fragment(ACFModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)

    @model_validator(mode="after")
    def _validate_range(self) -> Fragment:
        if self.end <= self.start:
            raise ValueError("fragment end must be greater than start")
        return self


class AudioTrack(ACFModel):
    asset_id: str
    in_sec: float = Field(alias="in", ge=0)
    out_sec: float = Field(alias="out", gt=0)
    timeline_start: float = Field(default=0.0, ge=0)
    timeline_end: float | None = Field(default=None, gt=0)
    fade_in: float = Field(default=0.2, ge=0)
    fade_out: float = Field(default=0.5, ge=0)
    loudness_lufs: float = Field(default=-14.0, ge=-70, le=0)
    volume: float = Field(default=1.0, ge=0.0, le=4.0)

    @model_validator(mode="after")
    def _validate_range(self) -> AudioTrack:
        if self.out_sec <= self.in_sec:
            raise ValueError("audio out must be greater than in")
        if self.timeline_end is not None and self.timeline_end <= self.timeline_start:
            raise ValueError("audio timeline_end must be greater than timeline_start")
        return self


class Keyframe(ACFModel):
    """Animation keyframe for a video segment.

    ``time`` is relative to the segment's timeline_start (seconds). Only
    populated properties are interpolated; omitted properties fall back to the
    segment's static value.
    """

    time: float = Field(ge=0)
    opacity: float | None = Field(default=None, ge=0.0, le=1.0)
    scale: float | None = Field(default=None, ge=0.1, le=4.0)
    pos_x: float | None = None
    pos_y: float | None = None
    rotation: float | None = Field(default=None, ge=-180.0, le=180.0)


class VideoSegment(ACFModel):
    asset_id: str
    in_sec: float = Field(alias="in", ge=0)
    out_sec: float = Field(alias="out", gt=0)
    timeline_start: float = Field(ge=0)
    timeline_end: float = Field(gt=0)
    speed: float = Field(default=1.0, gt=0)
    zoom: tuple[float, float] | None = None
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    transition: Literal["cut", "fade", "wipe"] = "cut"
    pos_x: float = 0.0
    pos_y: float = 0.0
    rotation: float = Field(default=0.0, ge=-180.0, le=180.0)
    scale: float = Field(default=1.0, ge=0.1, le=4.0)
    crop_top: float = Field(default=0.0, ge=0.0, le=45.0)
    crop_bottom: float = Field(default=0.0, ge=0.0, le=45.0)
    crop_left: float = Field(default=0.0, ge=0.0, le=45.0)
    crop_right: float = Field(default=0.0, ge=0.0, le=45.0)
    keyframes: list[Keyframe] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_range(self) -> VideoSegment:
        if self.out_sec <= self.in_sec:
            raise ValueError("video segment out must be greater than in")
        if self.timeline_end <= self.timeline_start:
            raise ValueError("timeline_end must be greater than timeline_start")
        if self.zoom is not None and (self.zoom[0] <= 0 or self.zoom[1] <= 0):
            raise ValueError("zoom values must be positive")
        duration = self.timeline_end - self.timeline_start
        previous = -1.0
        for keyframe in self.keyframes:
            if keyframe.time < previous - 1e-6:
                raise ValueError("keyframes must be sorted by time")
            if keyframe.time > duration + 0.01:
                raise ValueError("keyframe time must be within segment duration")
            previous = keyframe.time
        return self


class VideoTrack(ACFModel):
    name: str = "main"
    segments: list[VideoSegment] = Field(default_factory=list)


class Hook(ACFModel):
    text: str
    start: float = Field(default=0.0, ge=0)
    end: float = Field(gt=0)

    @model_validator(mode="after")
    def _validate_range(self) -> Hook:
        if self.end <= self.start:
            raise ValueError("hook end must be greater than start")
        return self


class SubtitleEvent(ACFModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str

    @model_validator(mode="after")
    def _validate_range(self) -> SubtitleEvent:
        if self.end <= self.start:
            raise ValueError("subtitle end must be greater than start")
        return self


class Subtitles(ACFModel):
    style_id: str = "hook-dark-01"
    hook: Hook | None = None
    events: list[SubtitleEvent] = Field(default_factory=list)
    offset_x: float = 0.0
    offset_y: float = 0.0
    scale: float = Field(default=1.0, ge=0.2, le=4.0)
    rotation: float = Field(default=0.0, ge=-180.0, le=180.0)


class EditDecisionList(ACFModel):
    schema_version: int = SCHEMA_VERSION
    edl_id: str = Field(min_length=1)
    track_id: str = Field(min_length=1)
    fps: int = Field(ge=1, le=120)
    resolution: tuple[int, int] = (1080, 1920)
    duration_sec: float = Field(gt=0)
    fragment: Fragment
    audio: AudioTrack
    audio_tracks: list[AudioTrack] = Field(default_factory=list)
    video_tracks: list[VideoTrack] = Field(min_length=1)
    subtitles: Subtitles = Field(default_factory=Subtitles)
    overlays: list[dict] = Field(default_factory=list)
    seed: int | None = None

    @model_validator(mode="after")
    def _validate_edl(self) -> EditDecisionList:
        width, height = self.resolution
        if width <= 0 or height <= 0 or width >= height:
            raise ValueError("resolution must be a positive vertical frame")

        fragment_len = self.fragment.end - self.fragment.start
        if abs(fragment_len - self.duration_sec) > 0.01:
            raise ValueError("duration_sec must match fragment length")

        main_track = self.video_tracks[0]
        for track in self.video_tracks:
            previous_end = 0.0
            for segment in track.segments:
                if segment.timeline_start < previous_end - 1e-6:
                    raise ValueError("video segments must be sorted and must not overlap")
                if segment.timeline_end > self.duration_sec + 0.01:
                    raise ValueError("video segment exceeds EDL duration")
                previous_end = segment.timeline_end

        # main track may contain gaps; render/compile fills them with black.
        _ = main_track

        for audio_track in self.audio_tracks:
            if audio_track.out_sec > self.duration_sec + 0.01:
                raise ValueError("audio track exceeds EDL duration")

        self._validate_subtitles()
        return self

    def _validate_subtitles(self) -> None:
        subtitles = self.subtitles
        if subtitles.hook is not None and subtitles.hook.end > self.duration_sec + 0.01:
            raise ValueError("hook exceeds EDL duration")
        previous_end = 0.0
        for event in subtitles.events:
            if event.end > self.duration_sec + 0.01:
                raise ValueError("subtitle event exceeds EDL duration")
            if event.start < previous_end - 0.05:
                raise ValueError("subtitle events must not overlap by more than 50 ms")
            previous_end = event.end
