from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from audio_analyzer import TranscriptSegment, WordTimestamp

logger = logging.getLogger(__name__)


def generate_ass_subtitles(
    *,
    output_path: Path,
    hook_text: str,
    segments: list[TranscriptSegment],
    video_width: int = 1080,
    video_height: int = 1920,
    hook_duration: float = 3.5,
) -> Path:
    """
    Generate an .ass subtitle file with:
    - hook text at top safe area for first `hook_duration` seconds
    - transcribed lyrics in center, grouped into 3-4 word chunks
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    header = _build_header(video_width=video_width, video_height=video_height)
    events: list[str] = []

    # Hook (first 3.5 seconds)
    if hook_text.strip():
        hook = _sanitize_text(hook_text.strip())
        # Place in upper safe zone. MarginV in style is used, but we can also use \pos.
        # We'll use an alignment/pos override: centered horizontally, y around 320px.
        hook_start = 0.0
        hook_end = min(hook_duration, 3.5)
        events.append(
            f"Dialogue: 0,{_fmt_time(hook_start)},{_fmt_time(hook_end)},Hook,,0,0,0,,"
            f"{{\\an8\\fad(120,200)}}{hook}"
        )

    # Lyrics
    lyric_events = _build_lyric_events(segments)
    events.extend(lyric_events)

    content = header + "\n".join(events) + "\n"
    output_path.write_text(content, encoding="utf-8-sig")
    logger.info("Wrote subtitles: %s (%d events)", output_path, len(events))
    return output_path


def _build_header(*, video_width: int, video_height: int) -> str:
    # Safe margins for Reels/Shorts: top 250px, bottom 350px
    # We'll set styles accordingly.
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hook,Arial,72,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,1.5,8,90,90,280,1
Style: Lyrics,Arial,68,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,1.5,5,90,90,420,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _build_lyric_events(segments: list[TranscriptSegment]) -> list[str]:
    chunks = _chunks_from_segments(segments, max_words=4)
    events: list[str] = []
    for start, end, text in chunks:
        if end <= start:
            end = start + 0.4
        safe = _sanitize_text(text)
        if not safe:
            continue
        # Center alignment (5) places text in middle of screen.
        # Slight fade for readability.
        events.append(
            f"Dialogue: 0,{_fmt_time(start)},{_fmt_time(end)},Lyrics,,0,0,0,,"
            f"{{\\an5\\fad(80,120)}}{safe}"
        )
    return events


def _chunks_from_segments(
    segments: list[TranscriptSegment],
    *,
    max_words: int = 4,
) -> list[tuple[float, float, str]]:
    """
    Convert whisper segments/words into display chunks of 3-4 words.
    Returns list of (start, end, text) relative to fragment start.
    """
    # Prefer word-level timestamps when available.
    words: list[tuple[str, float, float]] = []  # (word, start, end)
    for seg in segments:
        seg_words = getattr(seg, "words", None) or []
        if seg_words:
            for w in seg_words:
                token = str(getattr(w, "word", "")).strip()
                if token:
                    words.append((token, float(getattr(w, "start", 0.0)), float(getattr(w, "end", 0.0))))
        else:
            # Fallback: split segment text evenly across its duration
            tokens = [t for t in str(getattr(seg, "text", "")).strip().split() if t]
            if not tokens:
                continue
            seg_start = float(getattr(seg, "start", 0.0))
            seg_end = float(getattr(seg, "end", seg_start))
            seg_dur = max(0.2, seg_end - seg_start)
            step = seg_dur / len(tokens)
            for i, tok in enumerate(tokens):
                ws = seg_start + i * step
                we = ws + step
                words.append((tok, ws, we))

    if not words:
        return []

    chunks: list[tuple[float, float, str]] = []
    i = 0
    n = len(words)
    while i < n:
        remaining = n - i
        size = min(max_words, remaining)
        if remaining == 5:
            size = 3  # split 3+2
        elif remaining == 1 and chunks:
            prev_start, prev_end, prev_text = chunks[-1]
            chunks[-1] = (prev_start, max(prev_end, words[i][2]), (prev_text + " " + words[i][0]).strip())
            i += 1
            continue
        group = words[i : i + size]
        start = max(0.0, group[0][1])
        end = max(start + 0.2, group[-1][2])
        text = " ".join(w[0] for w in group).strip()
        if len(text) > 42 and len(group) > 2:
            mid = len(group) // 2
            g1 = group[:mid]
            g2 = group[mid:]
            chunks.append((max(0.0, g1[0][1]), max(g1[0][1] + 0.2, g1[-1][2]), " ".join(w[0] for w in g1).strip()))
            chunks.append((max(0.0, g2[0][1]), max(g2[0][1] + 0.2, g2[-1][2]), " ".join(w[0] for w in g2).strip()))
        else:
            chunks.append((start, end, text))
        i += size

    # Trim overlaps
    trimmed: list[tuple[float, float, str]] = []
    for start, end, text in chunks:
        if trimmed:
            ps, pe, pt = trimmed[-1]
            if start < pe:
                trimmed[-1] = (ps, max(ps + 0.2, start - 0.05), pt)
        if end - start < 0.35:
            end = start + 0.35
        trimmed.append((start, end, text))

    final: list[tuple[float, float, str]] = []
    for start, end, text in trimmed:
        start = max(0.0, start)
        end = max(start + 0.2, end)
        if text:
            final.append((round(start, 3), round(end, 3), text))
    return final


def _sanitize_text(text: str) -> str:
    # ASS uses braces for override blocks and backslashes for commands.
    # Also newlines should be \N.
    s = text.replace("\\", "/")
    s = s.replace("{", "(").replace("}", ")")
    s = s.replace("\r", " ").replace("\n", " ").strip()
    # Collapse whitespace
    s = " ".join(s.split())
    return s


def _fmt_time(seconds: float) -> str:
    if seconds < 0:
        seconds = 0
    cs_total = int(round(seconds * 100))
    cs = cs_total % 100
    s_total = cs_total // 100
    s = s_total % 60
    m_total = s_total // 60
    m = m_total % 60
    h = m_total // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"
