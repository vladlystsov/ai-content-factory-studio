from __future__ import annotations

import json
import subprocess
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.config import Settings
from app.media.tools import find_ffmpeg_tool


@dataclass(frozen=True)
class MediaProbe:
    """Normalized media metadata extracted from ffprobe (or the built-in WAV fallback)."""

    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    sample_rate: int | None = None
    channels: int | None = None
    has_audio: bool = False
    has_video: bool = False
    format_name: str | None = None
    bit_rate: int | None = None
    source: str = "none"
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["warnings"] = list(self.warnings)
        return data


def _to_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result != result or result in (float("inf"), float("-inf")):
        return None
    return result


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _positive_int(value: Any) -> int | None:
    parsed = _to_int(value)
    return parsed if parsed is not None and parsed > 0 else None


def _parse_fps(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value)
    if "/" in text:
        num, _, den = text.partition("/")
        numerator = _to_float(num)
        denominator = _to_float(den)
        if numerator is None or not denominator:
            return None
        fps = numerator / denominator
    else:
        fps = _to_float(text)
    if fps is None or fps <= 0:
        return None
    return round(fps, 3)


def parse_ffprobe_json(payload: dict[str, Any]) -> MediaProbe:
    """Convert `ffprobe -print_format json -show_format -show_streams` output to MediaProbe."""
    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    video_streams = [
        s
        for s in streams
        if s.get("codec_type") == "video"
        and not (s.get("disposition") or {}).get("attached_pic")
    ]
    video_stream = video_streams[0] if video_streams else None

    duration = _to_float(fmt.get("duration"))
    if duration is None and audio_stream is not None:
        duration = _to_float(audio_stream.get("duration"))
    if duration is None and video_stream is not None:
        duration = _to_float(video_stream.get("duration"))

    fps = None
    if video_stream is not None:
        fps = _parse_fps(video_stream.get("avg_frame_rate"))
        if fps is None or fps <= 0:
            fps = _parse_fps(video_stream.get("r_frame_rate"))

    return MediaProbe(
        duration_sec=round(duration, 6) if duration is not None and duration >= 0 else None,
        width=_positive_int(video_stream.get("width")) if video_stream else None,
        height=_positive_int(video_stream.get("height")) if video_stream else None,
        fps=fps,
        sample_rate=_to_int(audio_stream.get("sample_rate")) if audio_stream else None,
        channels=_to_int(audio_stream.get("channels")) if audio_stream else None,
        has_audio=audio_stream is not None,
        has_video=video_stream is not None,
        format_name=str(fmt.get("format_name")) if fmt.get("format_name") else None,
        bit_rate=_to_int(fmt.get("bit_rate")),
        source="ffprobe",
    )


def probe_wav_builtin(path: Path) -> MediaProbe | None:
    """Minimal WAV probe without external tools (used in tests and when ffprobe is absent)."""
    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            frames = wf.getnframes()
    except (wave.Error, OSError, EOFError):
        return None
    if sample_rate <= 0:
        return None
    duration = frames / sample_rate
    return MediaProbe(
        duration_sec=round(duration, 6),
        sample_rate=sample_rate,
        channels=channels,
        has_audio=True,
        has_video=False,
        format_name="wav",
        source="builtin",
    )


def probe_media(
    path: Path,
    settings: Settings,
    *,
    kind: str | None = None,
) -> MediaProbe:
    """Probe a media file with ffprobe; fall back to a built-in WAV probe or hints."""
    warnings: list[str] = []
    ffprobe = find_ffmpeg_tool("ffprobe", settings.ffprobe_path)
    if ffprobe is not None:
        try:
            completed = subprocess.run(
                [
                    str(ffprobe),
                    "-v",
                    "error",
                    "-print_format",
                    "json",
                    "-show_format",
                    "-show_streams",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if completed.returncode == 0 and completed.stdout.strip():
                parsed = parse_ffprobe_json(json.loads(completed.stdout))
                # Newer ffprobe versions may return rc=0 with a 0x0 video stream for
                # corrupt images; treat that as a probe failure instead of an asset.
                if kind == "image" and parsed.width is None:
                    warnings.append("ffprobe завершился с ошибкой")
                else:
                    return parsed
            else:
                warnings.append("ffprobe завершился с ошибкой")
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            warnings.append(f"ffprobe недоступен: {exc}")
    else:
        warnings.append("ffprobe не найден; используется встроенный probe")

    wav = probe_wav_builtin(path)
    if wav is not None:
        return MediaProbe(
            duration_sec=wav.duration_sec,
            width=wav.width,
            height=wav.height,
            fps=wav.fps,
            sample_rate=wav.sample_rate,
            channels=wav.channels,
            has_audio=wav.has_audio,
            has_video=wav.has_video,
            format_name=wav.format_name,
            bit_rate=wav.bit_rate,
            source=wav.source,
            warnings=tuple(warnings),
        )

    # Without ffprobe we cannot inspect non-WAV media; keep what the caller told us.
    return MediaProbe(
        has_audio=kind == "audio",
        has_video=kind == "video",
        source="none",
        warnings=tuple(warnings + ["метаданные медиа недоступны без FFmpeg/ffprobe"]),
    )
