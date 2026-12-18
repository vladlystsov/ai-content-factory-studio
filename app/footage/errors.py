from __future__ import annotations


class FootageNotFound(LookupError):
    pass


class FootageValidationError(ValueError):
    pass


class EdlNotFound(LookupError):
    pass


class EdlValidationError(ValueError):
    pass


class StyleValidationError(ValueError):
    pass


class FontNotFound(LookupError):
    pass


class FontValidationError(ValueError):
    pass
