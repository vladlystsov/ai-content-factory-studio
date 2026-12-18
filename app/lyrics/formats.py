from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from app.contracts import LyricsDocument, LyricsFlags, LyricsLine, LyricsWord
from app.lyrics.errors import LyricsFormatError, LyricsValidationError
from app.lyrics.lrc import LrcDocument, LrcLine, LrcWord, parse_lrc

MAX_LINE_CHARS = 90
MAX_CHARS_PER_SECOND = 25.0
LOW_CONFIDENCE_THRESHOLD = 0.5
MAX_OVERLAP_MS = 50
DEFAULT_LINE_MS = 3000

_SRT_TIME = r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
_SRT_CUE_RE = re.compile(rf"^\s*{_SRT_TIME}\s*-->\s*{_SRT_TIME}(?:\s+.*)?$")
_TAG_RE = re.compile(r"<[^>]+>")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\ufeff\u200b\u200c\u200d\u2060"))
_PUNCT_MAP = str.maketrans(
    {
        "\u00a0": " ",
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
    }
)


def normalize_text(text: str) -> str:
    """Normalize whitespace, quotes, dashes and invisible characters."""
    cleaned = text.translate(_ZERO_WIDTH).translate(_PUNCT_MAP)
    return " ".join(cleaned.split())


def _fraction_ms(value: str) -> int:
    digits = (value + "000")[:3]
    return int(digits)


def _srt_to_ms(hours: str, minutes: str, seconds: str, fraction: str) -> int:
    return (
        (int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000
        + _fraction_ms(fraction)
    )


def _ms_to_srt(ms: int) -> str:
    total = max(0, int(ms))
    hours, remainder = divmod(total, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _ms_to_ass(ms: int) -> str:
    total = max(0, int(ms))
    hours, remainder = divmod(total, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    centis = millis // 10
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centis:02d}"


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise LyricsFormatError("Не удалось определить кодировку файла (нужен UTF-8 или CP1251)")


def parse_srt(text: str) -> list[LyricsLine]:
    """Parse SubRip (.srt) cues into ordered lyric lines."""
    if text.startswith("\ufeff"):
        text = text[1:]
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    entries: list[tuple[int, int, str]] = []
    for block in blocks:
        raw_lines = [item.strip() for item in block.splitlines() if item.strip()]
        if not raw_lines:
            continue
        cue_index = next(
            (idx for idx, item in enumerate(raw_lines) if _SRT_CUE_RE.match(item)),
            None,
        )
        if cue_index is None:
            continue
        match = _SRT_CUE_RE.match(raw_lines[cue_index])
        if match is None:
            continue
        start_ms = _srt_to_ms(*match.group(1, 2, 3, 4))
        end_ms = _srt_to_ms(*match.group(5, 6, 7, 8))
        if end_ms <= start_ms:
            end_ms = start_ms + 1000
        body_lines = raw_lines[cue_index + 1 :]
        body = normalize_text(_TAG_RE.sub("", " ".join(body_lines)))
        if not body:
            continue
        entries.append((start_ms, end_ms, body))

    entries.sort(key=lambda item: (item[0], item[1]))
    return [
        LyricsLine(
            index=idx,
            start_ms=start,
            end_ms=end,
            text=body,
            raw_text=body,
            confidence=1.0,
        )
        for idx, (start, end, body) in enumerate(entries)
    ]


def parse_plain_text(text: str, duration_sec: float = 0.0) -> list[LyricsLine]:
    """Distribute un-timed text evenly over the track duration."""
    rows = [normalize_text(line) for line in text.splitlines()]
    rows = [row for row in rows if row]
    if not rows:
        return []
    duration_ms = max(0, int(duration_sec * 1000))
    if duration_ms <= 0:
        duration_ms = len(rows) * DEFAULT_LINE_MS
    slot = max(500, duration_ms // len(rows))
    lines: list[LyricsLine] = []
    for idx, row in enumerate(rows):
        start = min(duration_ms - 300, idx * slot)
        start = max(0, start)
        end = min(duration_ms, start + max(400, slot - 120))
        if end <= start:
            end = min(duration_ms, start + 300)
        if end <= start:
            end = start + 300
        lines.append(
            LyricsLine(
                index=idx,
                start_ms=start,
                end_ms=end,
                text=row,
                raw_text=row,
                confidence=0.0,
                flags=["approximate_timing"],
            )
        )
    return lines


def lines_from_lrc_document(parsed: LrcDocument) -> list[LyricsLine]:
    lines: list[LyricsLine] = []
    for idx, line in enumerate(parsed.lines):
        next_start = parsed.lines[idx + 1].time_ms if idx + 1 < len(parsed.lines) else None
        default_end = line.time_ms + max(1000, min(8000, len(line.text) * 70))
        line_end = next_start if next_start is not None and next_start > line.time_ms else default_end
        words: list[LyricsWord] = []
        for word in line.words:
            word_start = max(line.time_ms, min(line_end, word.start_ms))
            word_end = max(word_start, min(line_end, word.end_ms))
            words.append(
                LyricsWord(
                    index=len(words),
                    start_ms=word_start,
                    end_ms=word_end,
                    text=normalize_text(word.text),
                    confidence=1.0,
                )
            )
        lines.append(
            LyricsLine(
                index=idx,
                start_ms=line.time_ms,
                end_ms=line_end,
                text=normalize_text(line.text),
                raw_text=line.text,
                confidence=1.0,
                words=words,
            )
        )
    return lines


def parse_import(
    filename: str,
    data: bytes,
    *,
    track_id: str,
    duration_sec: float = 0.0,
    language: str = "ru",
) -> LyricsDocument:
    """Parse an imported .lrc/.srt/.txt file into a LyricsDocument."""
    ext = Path(filename or "lyrics.txt").suffix.lower()
    text = _decode_text(data)
    if ext == ".lrc":
        parsed = parse_lrc(text)
        lines = lines_from_lrc_document(parsed)
    elif ext == ".srt":
        lines = parse_srt(text)
    elif ext in {".txt", ".text"}:
        lines = parse_plain_text(text, duration_sec)
    else:
        raise LyricsFormatError(
            f"Неподдерживаемый формат файла: {ext or '(без расширения)'} (нужен .lrc, .srt или .txt)"
        )
    if not lines:
        raise LyricsFormatError("В файле не найдено ни одной строки текста")

    raw_text = text.strip()
    return LyricsDocument(
        document_id=str(uuid.uuid4()),
        track_id=track_id,
        language=language,
        source="imported",
        version=1,
        raw_text=raw_text,
        normalized_text=normalize_text(raw_text),
        lines=lines,
    )


def to_lrc_document(
    document: LyricsDocument, *, metadata: dict[str, str] | None = None
) -> LrcDocument:
    lrc_lines: list[LrcLine] = []
    for line in sorted(document.lines, key=lambda item: item.start_ms):
        words = tuple(
            LrcWord(start_ms=word.start_ms, end_ms=word.end_ms, text=word.text)
            for word in sorted(line.words, key=lambda item: item.start_ms)
        )
        lrc_lines.append(LrcLine(time_ms=line.start_ms, text=line.text, words=words))
    clean_meta = {key: value for key, value in (metadata or {}).items() if value}
    return LrcDocument(metadata=clean_meta, lines=lrc_lines)


def format_srt(document: LyricsDocument) -> str:
    blocks: list[str] = []
    for idx, line in enumerate(sorted(document.lines, key=lambda item: item.start_ms), start=1):
        end_ms = line.end_ms if line.end_ms > line.start_ms else line.start_ms + 1000
        blocks.append(
            f"{idx}\n{_ms_to_srt(line.start_ms)} --> {_ms_to_srt(end_ms)}\n{line.text}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _ass_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\r", "")
        .replace("\n", "\\N")
    )


def format_ass(document: LyricsDocument) -> str:
    events: list[str] = []
    for line in sorted(document.lines, key=lambda item: item.start_ms):
        end_ms = line.end_ms if line.end_ms > line.start_ms else line.start_ms + 1000
        events.append(
            "Dialogue: 0,"
            f"{_ms_to_ass(line.start_ms)},{_ms_to_ass(end_ms)},"
            f"Default,,0,0,0,,{_ass_escape(line.text)}"
        )
    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
            "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
            "MarginR, MarginV, Encoding"
        ),
        (
            "Style: Default,Arial,64,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
            "0,0,0,0,100,100,0,0,1,3,2,2,80,80,250,1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events,
    ]
    return "\n".join(header) + "\n"


def compute_flags(document: LyricsDocument) -> LyricsFlags:
    low_confidence: list[int] = []
    too_fast: list[int] = []
    too_long: list[int] = []
    overlapping: list[int] = []
    empty: list[int] = []
    approximate: list[int] = []

    previous_end: int | None = None
    for line in document.lines:
        index = line.index
        text = line.text.strip()
        if line.confidence < LOW_CONFIDENCE_THRESHOLD:
            low_confidence.append(index)
        if not text:
            empty.append(index)
        if len(text) > MAX_LINE_CHARS:
            too_long.append(index)
        duration_sec = max(1, line.end_ms - line.start_ms) / 1000.0
        if len(text) / duration_sec > MAX_CHARS_PER_SECOND:
            too_fast.append(index)
        if previous_end is not None and line.start_ms < previous_end - MAX_OVERLAP_MS:
            overlapping.append(index)
        if "approximate_timing" in line.flags:
            approximate.append(index)
        previous_end = line.end_ms if previous_end is None else max(previous_end, line.end_ms)

    return LyricsFlags(
        low_confidence_lines=low_confidence,
        unknown_words=[],
        too_fast_lines=too_fast,
        too_long_lines=too_long,
        overlapping_lines=overlapping,
        empty_lines=empty,
        approximate_lines=approximate,
    )


def issues_from_flags(flags: LyricsFlags) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for index in flags.empty_lines:
        issues.append({"code": "empty_line", "line": index, "message": "Пустая строка"})
    for index in flags.overlapping_lines:
        issues.append(
            {
                "code": "overlap",
                "line": index,
                "message": "Строка пересекается с предыдущей более чем на 50 мс",
            }
        )
    for index in flags.low_confidence_lines:
        issues.append(
            {
                "code": "low_confidence",
                "line": index,
                "message": "Низкая уверенность распознавания строки",
            }
        )
    for index in flags.too_fast_lines:
        issues.append(
            {
                "code": "too_fast",
                "line": index,
                "message": f"Слишком быстрое чтение (> {MAX_CHARS_PER_SECOND:g} символов/с)",
            }
        )
    for index in flags.too_long_lines:
        issues.append(
            {
                "code": "too_long",
                "line": index,
                "message": f"Строка длиннее {MAX_LINE_CHARS} символов",
            }
        )
    for index in flags.approximate_lines:
        issues.append(
            {
                "code": "approximate_timing",
                "line": index,
                "message": "Время строки распределено приблизительно",
            }
        )
    return issues


def normalize_document(
    document: LyricsDocument,
    *,
    track_id: str,
    existing: LyricsDocument | None = None,
    bump_version: bool = True,
) -> LyricsDocument:
    """Sort/reindex lines, clamp timings, normalize text and compute flags."""
    ordered = sorted(document.lines, key=lambda item: (item.start_ms, item.end_ms))
    normalized_lines: list[LyricsLine] = []
    previous_end: int | None = None
    previous_index: int | None = None

    for index, line in enumerate(ordered):
        start = max(0, int(line.start_ms))
        end = max(start + 1, int(line.end_ms))
        if previous_end is not None and start < previous_end - MAX_OVERLAP_MS:
            raise LyricsValidationError(
                f"Строки {previous_index} и {index} пересекаются более чем на {MAX_OVERLAP_MS} мс"
            )
        if previous_end is not None and start < previous_end:
            start = previous_end
        if end <= start:
            end = start + 1

        raw_text = line.raw_text if line.raw_text is not None else line.text
        text = normalize_text(line.text)
        confidence = line.confidence
        if document.source == "manual" and confidence == 0.0:
            confidence = 1.0

        source_words = sorted(line.words, key=lambda item: (item.start_ms, item.end_ms))
        words: list[LyricsWord] = []
        for word_index, word in enumerate(source_words):
            word_start = max(start, min(end, int(word.start_ms)))
            word_end = max(word_start, min(end, int(word.end_ms)))
            if word_end <= word_start and word_start < end:
                word_end = min(end, word_start + 500)
            words.append(
                LyricsWord(
                    index=word_index,
                    start_ms=word_start,
                    end_ms=word_end,
                    text=normalize_text(word.text),
                    confidence=word.confidence,
                )
            )

        line_flags: list[str] = []
        if "approximate_timing" in line.flags:
            line_flags.append("approximate_timing")
        if confidence < LOW_CONFIDENCE_THRESHOLD:
            line_flags.append("low_confidence")
        if not text:
            line_flags.append("empty")
        if len(text) > MAX_LINE_CHARS:
            line_flags.append("too_long")
        duration_sec = max(1, end - start) / 1000.0
        if len(text) / duration_sec > MAX_CHARS_PER_SECOND:
            line_flags.append("too_fast")

        normalized_lines.append(
            LyricsLine(
                index=index,
                start_ms=start,
                end_ms=end,
                text=text,
                raw_text=raw_text,
                confidence=confidence,
                flags=line_flags,
                words=words,
            )
        )
        previous_end = end
        previous_index = index

    if existing is not None:
        document_id = existing.document_id
        version = existing.version + (1 if bump_version else 0)
        source = existing.source
    else:
        document_id = document.document_id or str(uuid.uuid4())
        version = max(1, document.version)
        source = document.source

    raw_text = document.raw_text.strip()
    if not raw_text:
        raw_text = "\n".join(line.raw_text or line.text for line in normalized_lines)
    if normalized_lines:
        normalized_text = "\n".join(line.text for line in normalized_lines)
    else:
        normalized_text = normalize_text(raw_text)

    result = LyricsDocument(
        schema_version=document.schema_version,
        document_id=document_id,
        track_id=track_id,
        language=document.language or "ru",
        source=source,
        version=version,
        raw_text=raw_text,
        normalized_text=normalized_text,
        lines=normalized_lines,
        flags=LyricsFlags(),
    )
    result.flags = compute_flags(result)
    return result
