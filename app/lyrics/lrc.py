from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_META_RE = re.compile(r"^\[([A-Za-z][A-Za-z0-9_-]*):(.*)]$")
_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?]")
_WORD_RE = re.compile(r"<(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?>")


class LrcParseError(ValueError):
    """Raised when an LRC document cannot be parsed."""


@dataclass(frozen=True)
class LrcWord:
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class LrcLine:
    time_ms: int
    text: str
    words: tuple[LrcWord, ...] = ()


@dataclass
class LrcDocument:
    metadata: dict[str, str] = field(default_factory=dict)
    lines: list[LrcLine] = field(default_factory=list)


def _fraction_to_ms(fraction: str | None) -> int:
    if not fraction:
        return 0
    if len(fraction) == 1:
        return int(fraction) * 100
    if len(fraction) == 2:
        return int(fraction) * 10
    return int(fraction[:3])


def _to_ms(minutes: str, seconds: str, fraction: str | None) -> int:
    return (int(minutes) * 60 + int(seconds)) * 1000 + _fraction_to_ms(fraction)


def _format_time(ms: int) -> str:
    ms = max(0, ms)
    minutes, remainder = divmod(ms, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{minutes:02d}:{seconds:02d}.{millis // 10:02d}"


def _parse_line_text(text: str, line_start_ms: int) -> tuple[str, list[tuple[int, str]]]:
    """Extract enhanced word tags from line text."""
    matches = list(_WORD_RE.finditer(text))
    if not matches:
        return text.strip(), []

    words: list[tuple[int, str]] = []
    for idx, match in enumerate(matches):
        start = _to_ms(match.group(1), match.group(2), match.group(3))
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        chunk = text[match.end() : end].strip()
        if chunk:
            words.append((start, chunk))
    plain = " ".join(chunk for _, chunk in words).strip()
    return plain or text.strip(), words


def parse_lrc(text: str) -> LrcDocument:
    """Parse simple or enhanced LRC.

    Supports metadata tags, `[offset:ms]` (positive value shifts lyrics earlier),
    multiple time tags on one line, and enhanced `<mm:ss.xx>` word tags.
    """
    if text.startswith("\ufeff"):
        text = text[1:]

    metadata: dict[str, str] = {}
    raw_entries: list[tuple[int, str, list[tuple[int, str]]]] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        meta = _META_RE.match(line)
        if meta and not _TIME_RE.match(line):
            metadata[meta.group(1).lower()] = meta.group(2).strip()
            continue

        time_matches = list(_TIME_RE.finditer(line))
        if not time_matches:
            continue

        # Time tags must be at the beginning of the line (ignoring whitespace).
        cursor = 0
        for match in time_matches:
            if line[cursor : match.start()].strip():
                break
            cursor = match.end()

        payload = line[cursor:].strip()
        if not payload:
            continue

        for match in time_matches:
            if match.end() > cursor:
                break
            time_ms = _to_ms(match.group(1), match.group(2), match.group(3))
            plain, words = _parse_line_text(payload, time_ms)
            raw_entries.append((time_ms, plain, words))

    offset_ms = 0
    if "offset" in metadata:
        try:
            offset_ms = int(float(metadata["offset"]))
        except ValueError as exc:
            raise LrcParseError(f"invalid offset value: {metadata['offset']!r}") from exc

    raw_entries.sort(key=lambda item: item[0])
    shifted = [(max(0, t - offset_ms), plain, words) for t, plain, words in raw_entries]

    lines: list[LrcLine] = []
    for idx, (time_ms, plain, word_tags) in enumerate(shifted):
        next_time = shifted[idx + 1][0] if idx + 1 < len(shifted) else None
        default_end = time_ms + max(1000, min(8000, len(plain) * 70))
        line_end = next_time if next_time is not None and next_time > time_ms else default_end

        if word_tags:
            words: list[LrcWord] = []
            for w_idx, (w_start, w_text) in enumerate(word_tags):
                w_end = (
                    word_tags[w_idx + 1][0]
                    if w_idx + 1 < len(word_tags)
                    else line_end
                )
                if w_end < w_start:
                    w_end = w_start
                words.append(LrcWord(start_ms=max(time_ms, w_start), end_ms=w_end, text=w_text))
            lines.append(LrcLine(time_ms=time_ms, text=plain, words=tuple(words)))
        else:
            lines.append(LrcLine(time_ms=time_ms, text=plain))

    return LrcDocument(metadata=metadata, lines=lines)


def format_lrc(document: LrcDocument, *, enhanced: bool = False) -> str:
    """Serialize an LRC document to UTF-8 text."""
    out: list[str] = []
    for key in ("ti", "ar", "al", "by", "offset"):
        if key in document.metadata:
            out.append(f"[{key}:{document.metadata[key]}]")

    for line in sorted(document.lines, key=lambda item: item.time_ms):
        stamp = _format_time(line.time_ms)
        if enhanced and line.words:
            body = " ".join(f"<{_format_time(word.start_ms)}>{word.text}" for word in line.words)
        else:
            body = line.text
        out.append(f"[{stamp}]{body}")

    return "\n".join(out) + ("\n" if out else "")


def read_lrc_file(path: Path) -> LrcDocument:
    """Read an LRC file trying UTF-8 (with/without BOM), then cp1251."""
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return parse_lrc(raw.decode(encoding))
        except UnicodeDecodeError:
            continue
    raise LrcParseError(f"cannot decode LRC file as UTF-8 or cp1251: {path}")
