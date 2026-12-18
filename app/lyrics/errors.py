from __future__ import annotations


class LyricsNotFound(LookupError):
    """Raised when a track has no saved lyrics document."""


class LyricsValidationError(ValueError):
    """Raised when a lyrics document violates timing or structure rules."""


class LyricsFormatError(ValueError):
    """Raised when an imported lyrics file is malformed or unsupported."""
