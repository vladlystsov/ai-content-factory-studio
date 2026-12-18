from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.contracts.base import SCHEMA_VERSION, ACFModel

LyricsSource = Literal["whisper", "aligned", "manual", "imported"]


class LyricsWord(ACFModel):
    index: int = Field(ge=0)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str
    confidence: float = Field(default=0.0, ge=0, le=1)

    @model_validator(mode="after")
    def _validate_range(self) -> LyricsWord:
        if self.end_ms < self.start_ms:
            raise ValueError("word end_ms must be >= start_ms")
        return self


class LyricsLine(ACFModel):
    index: int = Field(ge=0)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str
    raw_text: str | None = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    flags: list[str] = Field(default_factory=list)
    words: list[LyricsWord] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_line(self) -> LyricsLine:
        if self.end_ms < self.start_ms:
            raise ValueError("line end_ms must be >= start_ms")
        for word in self.words:
            if word.start_ms < self.start_ms or word.end_ms > self.end_ms:
                raise ValueError("word timing must be inside its line")
            if word.end_ms < self.start_ms or word.start_ms > self.end_ms:
                raise ValueError("word timing must intersect its line")
        if any(b.index <= a.index for a, b in zip(self.words, self.words[1:], strict=False)):
            raise ValueError("words must be ordered by index")
        return self


class LyricsFlags(ACFModel):
    low_confidence_lines: list[int] = Field(default_factory=list)
    unknown_words: list[str] = Field(default_factory=list)
    too_fast_lines: list[int] = Field(default_factory=list)
    too_long_lines: list[int] = Field(default_factory=list)
    overlapping_lines: list[int] = Field(default_factory=list)
    empty_lines: list[int] = Field(default_factory=list)
    approximate_lines: list[int] = Field(default_factory=list)


class LyricsDocument(ACFModel):
    schema_version: int = SCHEMA_VERSION
    document_id: str = Field(min_length=1)
    track_id: str = Field(min_length=1)
    language: str = "ru"
    source: LyricsSource = "manual"
    version: int = Field(default=1, ge=1)
    raw_text: str = ""
    normalized_text: str = ""
    lines: list[LyricsLine] = Field(default_factory=list)
    flags: LyricsFlags = Field(default_factory=LyricsFlags)

    @model_validator(mode="after")
    def _validate_lines(self) -> LyricsDocument:
        for previous, current in zip(self.lines, self.lines[1:], strict=False):
            if current.start_ms < previous.start_ms:
                raise ValueError("lyrics lines must be sorted by start_ms")
            if current.start_ms < previous.end_ms - 50:
                raise ValueError("lyrics lines must not overlap by more than 50 ms")
        return self
