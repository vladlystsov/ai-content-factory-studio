from __future__ import annotations

import json
import struct
import subprocess
import wave
from collections.abc import Iterator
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


_MAX_MOOV_BYTES = 64 * 1024 * 1024


def _iter_boxes(
    data: bytes, start: int = 0, end: int | None = None
) -> Iterator[tuple[bytes, int, int]]:
    """Yield `(type, payload_start, box_end)` for ISO BMFF boxes inside `data`."""
    limit = len(data) if end is None else min(end, len(data))
    pos = start
    while pos + 8 <= limit:
        size = struct.unpack_from(">I", data, pos)[0]
        box_type = data[pos + 4 : pos + 8]
        header = 8
        if size == 1:
            if pos + 16 > limit:
                break
            size = struct.unpack_from(">Q", data, pos + 8)[0]
            header = 16
        elif size == 0:
            size = limit - pos
        if size < header or pos + size > limit:
            break
        yield box_type, pos + header, pos + size
        pos += size


def _find_box(
    data: bytes, box_type: bytes, *, start: int = 0, end: int | None = None
) -> tuple[int, int] | None:
    for kind, payload_start, box_end in _iter_boxes(data, start, end):
        if kind == box_type:
            return payload_start, box_end
    return None


def _read_moov(path: Path, *, max_bytes: int = _MAX_MOOV_BYTES) -> bytes | None:
    try:
        file_size = path.stat().st_size
        with path.open("rb") as fh:
            pos = 0
            while pos + 8 <= file_size:
                fh.seek(pos)
                header = fh.read(16)
                if len(header) < 8:
                    return None
                size = struct.unpack_from(">I", header, 0)[0]
                box_type = header[4:8]
                header_size = 8
                if size == 1:
                    if len(header) < 16:
                        return None
                    size = struct.unpack_from(">Q", header, 8)[0]
                    header_size = 16
                elif size == 0:
                    size = file_size - pos
                if size < header_size or pos + size > file_size:
                    return None
                if box_type == b"moov":
                    payload_size = size - header_size
                    if payload_size > max_bytes:
                        return None
                    return header[header_size:] + fh.read(payload_size)
                pos += size
    except OSError:
        return None
    return None


def _parse_mvhd(body: bytes) -> tuple[int, int] | None:
    if len(body) < 20:
        return None
    version = body[0]
    if version == 1:
        if len(body) < 32:
            return None
        timescale, duration = struct.unpack_from(">IQ", body, 20)
    else:
        timescale, duration = struct.unpack_from(">II", body, 12)
    if timescale <= 0:
        return None
    return int(timescale), int(duration)


def _parse_mdhd(body: bytes) -> tuple[int, int] | None:
    if len(body) < 20:
        return None
    version = body[0]
    if version == 1:
        if len(body) < 32:
            return None
        timescale, duration = struct.unpack_from(">IQ", body, 20)
    else:
        timescale, duration = struct.unpack_from(">II", body, 12)
    if timescale <= 0:
        return None
    return int(timescale), int(duration)


def _parse_stts_fps(body: bytes, timescale: int) -> float | None:
    if len(body) < 8 or timescale <= 0:
        return None
    entry_count = struct.unpack_from(">I", body, 4)[0]
    if entry_count == 0 or len(body) < 8 + entry_count * 8:
        return None
    total_samples = 0
    total_ticks = 0
    for index in range(entry_count):
        count, delta = struct.unpack_from(">II", body, 8 + index * 8)
        total_samples += count
        total_ticks += count * delta
    if total_samples <= 0 or total_ticks <= 0:
        return None
    fps = total_samples * timescale / total_ticks
    return fps if fps > 0 else None


def probe_mp4_builtin(path: Path) -> MediaProbe | None:
    """Minimal MP4/MOV metadata parser used when ffprobe is unavailable."""
    moov = _read_moov(path)
    if moov is None:
        return None
    try:
        mvhd_box = _find_box(moov, b"mvhd")
        if mvhd_box is None:
            return None
        mvhd = _parse_mvhd(moov[mvhd_box[0] : mvhd_box[1]])
        if mvhd is None:
            return None
        movie_timescale, movie_duration = mvhd

        width: int | None = None
        height: int | None = None
        fps: float | None = None
        has_video = False
        has_audio = False
        track_durations: list[float] = []

        for box_type, payload_start, box_end in _iter_boxes(moov):
            if box_type != b"trak":
                continue
            trak = moov[payload_start:box_end]
            mdia = _find_box(trak, b"mdia")
            if mdia is None:
                continue
            mdia_bytes = trak[mdia[0] : mdia[1]]
            hdlr = _find_box(mdia_bytes, b"hdlr")
            if hdlr is None or hdlr[1] - hdlr[0] < 12:
                continue
            handler = mdia_bytes[hdlr[0] + 8 : hdlr[0] + 12]
            mdhd_box = _find_box(mdia_bytes, b"mdhd")
            mdhd = _parse_mdhd(mdia_bytes[mdhd_box[0] : mdhd_box[1]]) if mdhd_box else None
            if mdhd is not None and mdhd[1] > 0:
                track_durations.append(mdhd[1] / mdhd[0])
            if handler == b"soun":
                has_audio = True
                continue
            if handler != b"vide":
                continue
            has_video = True
            tkhd_box = _find_box(trak, b"tkhd")
            if tkhd_box is not None and tkhd_box[1] - tkhd_box[0] >= 8:
                tkhd = trak[tkhd_box[0] : tkhd_box[1]]
                raw_width, raw_height = struct.unpack_from(">II", tkhd, len(tkhd) - 8)
                parsed_width = raw_width >> 16
                parsed_height = raw_height >> 16
                if parsed_width > 0 and parsed_height > 0:
                    width, height = parsed_width, parsed_height
            if fps is None and mdhd is not None:
                minf = _find_box(mdia_bytes, b"minf")
                if minf is not None:
                    stbl = _find_box(mdia_bytes, b"stbl", start=minf[0], end=minf[1])
                    if stbl is not None:
                        stts = _find_box(mdia_bytes, b"stts", start=stbl[0], end=stbl[1])
                        if stts is not None:
                            fps = _parse_stts_fps(
                                mdia_bytes[stts[0] : stts[1]], mdhd[0]
                            )
    except struct.error:
        return None

    duration: float | None = None
    if movie_duration > 0:
        duration = movie_duration / movie_timescale
    elif track_durations:
        duration = max(track_durations)
    if duration is None and not has_video and not has_audio:
        return None
    return MediaProbe(
        duration_sec=round(duration, 6) if duration is not None and duration >= 0 else None,
        width=width,
        height=height,
        fps=round(fps, 3) if fps is not None else None,
        has_audio=has_audio,
        has_video=has_video,
        format_name="mov,mp4,m4a,3gp,3g2,mj2",
        source="builtin",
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

    mp4 = probe_mp4_builtin(path)
    if mp4 is not None:
        return MediaProbe(
            duration_sec=mp4.duration_sec,
            width=mp4.width,
            height=mp4.height,
            fps=mp4.fps,
            sample_rate=mp4.sample_rate,
            channels=mp4.channels,
            has_audio=mp4.has_audio,
            has_video=mp4.has_video,
            format_name=mp4.format_name,
            bit_rate=mp4.bit_rate,
            source=mp4.source,
            warnings=tuple(warnings),
        )

    # Without ffprobe we cannot inspect non-WAV/MP4 media; keep what the caller told us.
    return MediaProbe(
        has_audio=kind == "audio",
        has_video=kind == "video",
        source="none",
        warnings=tuple(warnings + ["метаданные медиа недоступны без FFmpeg/ffprobe"]),
    )
