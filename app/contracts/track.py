from __future__ import annotations

from pydantic import Field, model_validator

from app.contracts.base import SCHEMA_VERSION, ACFModel


class KeyInfo(ACFModel):
    note: str = Field(min_length=1)
    mode: str = Field(pattern=r"^(major|minor)$")
    confidence: float = Field(ge=0, le=1)


class EnergyCurvePoint(ACFModel):
    t: float = Field(ge=0)
    v: float = Field(ge=0, le=1)


class EnergyInfo(ACFModel):
    mean: float = Field(ge=0, le=1)
    curve: list[EnergyCurvePoint] = Field(default_factory=list)
    peak: float = Field(ge=0, le=1)


class Section(ACFModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    label: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _validate_range(self) -> Section:
        if self.end <= self.start:
            raise ValueError("section end must be greater than start")
        return self


class GenreInfo(ACFModel):
    label: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    alternatives: list[tuple[str, float]] = Field(default_factory=list)


class MoodInfo(ACFModel):
    label: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    tags: list[str] = Field(default_factory=list)


class VocalInfo(ACFModel):
    present: bool = False
    density: float = Field(default=0.0, ge=0, le=1)


class FeaturesInfo(ACFModel):
    spectral_centroid: float | None = Field(default=None, ge=0)
    percussiveness: float | None = Field(default=None, ge=0, le=1)
    brightness: float | None = Field(default=None, ge=0, le=1)


class ModelsInfo(ACFModel):
    beat: str | None = None
    key: str | None = None
    section: str | None = None
    genre: str | None = None
    mood: str | None = None
    whisper: str | None = None
    alignment: str | None = None


class TrackAnalysis(ACFModel):
    schema_version: int = SCHEMA_VERSION
    track_id: str = Field(min_length=1)
    duration_sec: float = Field(gt=0)
    bpm: float = Field(gt=0)
    beat_times: list[float] = Field(default_factory=list)
    downbeats: list[float] = Field(default_factory=list)
    key: KeyInfo | None = None
    energy: EnergyInfo | None = None
    sections: list[Section] = Field(default_factory=list)
    genre: GenreInfo | None = None
    mood: MoodInfo | None = None
    vocal: VocalInfo | None = None
    features: FeaturesInfo | None = None
    models: ModelsInfo = Field(default_factory=ModelsInfo)

    @model_validator(mode="after")
    def _validate_timeline(self) -> TrackAnalysis:
        for name, values in (("beat_times", self.beat_times), ("downbeats", self.downbeats)):
            if any(b < 0 or b > self.duration_sec for b in values):
                raise ValueError(f"{name} must be inside [0, duration_sec]")
            if any(b <= a for a, b in zip(values, values[1:], strict=False)):
                raise ValueError(f"{name} must be strictly increasing")

        previous_end = 0.0
        for section in self.sections:
            if section.end > self.duration_sec + 1e-6:
                raise ValueError("section exceeds track duration")
            if section.start < previous_end - 1e-6:
                raise ValueError("sections must be sorted and must not overlap")
            previous_end = section.end
        return self
