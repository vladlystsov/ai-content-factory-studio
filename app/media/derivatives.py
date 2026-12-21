from __future__ import annotations

import array
import json
import os
import subprocess
import sys
import threading
import uuid
import wave
from pathlib import Path

from app.config import Settings
from app.media.tools import find_ffmpeg_tool

WAVEFORM_SAMPLE_RATE = 2000
FILMSTRIP_HEIGHT = 160
THUMB_HEIGHT = 320
DEFAULT_THUMB_TIME = 1.0

# Bounds concurrent FFmpeg derivative builds so opening a timeline with many
# clips does not spawn a dozen ffmpeg processes at once.
_FFMPEG_SEMAPHORE = threading.BoundedSemaphore(3)

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class MediaDerivativeError(RuntimeError):
    """Raised when a preview derivative (waveform, filmstrip, thumb) cannot be built."""


def derivatives_root(settings: Settings) -> Path:
    return settings.workspace_root / "cache" / "derivatives"


def _lock_for(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[key] = lock
        return lock


def _tmp_sibling(path: Path) -> Path:
    return path.with_name(f".{path.stem}.{uuid.uuid4().hex}.tmp{path.suffix}")


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_sibling(path)
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _ffmpeg(settings: Settings) -> str:
    ffmpeg = find_ffmpeg_tool("ffmpeg", settings.ffmpeg_path)
    if ffmpeg is None:
        raise MediaDerivativeError(
            "FFmpeg не найден. Установите FFmpeg или укажите ACF_FFMPEG_PATH"
        )
    return str(ffmpeg)


def _peaks_from_pcm(values: array.array, bars: int, frame_width: int = 1) -> list[float]:
    """Split interleaved PCM samples into `bars` buckets and return normalized peaks.

    For multi-channel audio every bucket takes the loudest sample across all
    channels (an upper bound of the mixed envelope, computed in C-speed slices).
    """
    total = len(values) // frame_width
    if total <= 0 or bars <= 0:
        return []
    peaks: list[float] = []
    for index in range(bars):
        start = (index * total) // bars
        end = ((index + 1) * total) // bars
        if end <= start:
            end = min(total, start + 1)
        chunk = values[start * frame_width : end * frame_width]
        if not chunk:
            peaks.append(0.0)
            continue
        peak = max(max(chunk), -min(chunk))
        peaks.append(max(0.0, peak / 32768.0))
    top = max(peaks) or 1.0
    return [round(min(1.0, peak / top), 4) for peak in peaks]


def _wav_peaks(path: Path, bars: int) -> list[float]:
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    if channels <= 0 or rate <= 0 or width != 2:
        raise MediaDerivativeError("WAV не подходит для быстрого расчёта waveform")
    values = array.array("h")
    values.frombytes(raw[: len(raw) - (len(raw) % 2)])
    if sys.byteorder == "big":
        values.byteswap()
    return _peaks_from_pcm(values, bars, frame_width=channels)


def _ffmpeg_peaks(path: Path, bars: int, settings: Settings) -> list[float]:
    ffmpeg = _ffmpeg(settings)
    with _FFMPEG_SEMAPHORE:
        try:
            completed = subprocess.run(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    str(WAVEFORM_SAMPLE_RATE),
                    "-f",
                    "s16le",
                    "-",
                ],
                capture_output=True,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise MediaDerivativeError(f"FFmpeg не смог декодировать аудио: {exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()[:300]
        if "does not contain any stream" in detail:
            # Video without an audio track: render a flat (silent) waveform
            # instead of failing the timeline request.
            return [0.0] * bars
        raise MediaDerivativeError(detail or "FFmpeg вернул ошибку декодирования")
    raw = completed.stdout
    values = array.array("h")
    values.frombytes(raw[: len(raw) - (len(raw) % 2)])
    if sys.byteorder == "big":
        values.byteswap()
    return _peaks_from_pcm(values, bars)


def compute_waveform(
    source: Path, *, bars: int, cache_path: Path, settings: Settings
) -> dict:
    """Return cached waveform peaks for `source`, building them once.

    The result is a JSON-friendly dict with `bars`, `peaks` (0..1) and `silent`.
    WAV files are read with the stdlib (works without FFmpeg); every other
    container (including video with an audio track) goes through FFmpeg.
    """
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(cache_path):
        if cache_path.is_file():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and cached.get("bars") == bars:
                    return cached
            except (OSError, json.JSONDecodeError):
                pass
        peaks: list[float]
        if source.suffix.lower() == ".wav":
            try:
                peaks = _wav_peaks(source, bars)
            except (OSError, wave.Error, EOFError, MediaDerivativeError):
                peaks = _ffmpeg_peaks(source, bars, settings)
        else:
            peaks = _ffmpeg_peaks(source, bars, settings)
        payload = {
            "bars": bars,
            "peaks": peaks,
            "silent": bool(not peaks or max(peaks) <= 0.0),
        }
        _atomic_write_json(cache_path, payload)
        return payload


def render_filmstrip(
    source: Path,
    *,
    start: float,
    end: float,
    count: int,
    destination: Path,
    settings: Settings,
) -> None:
    """Render `count` frames between `start` and `end` as one horizontal JPEG sprite."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(destination):
        if destination.is_file() and destination.stat().st_size > 0:
            return
        ffmpeg = _ffmpeg(settings)
        duration = max(0.1, end - start)
        fps = max(0.1, count / duration)
        tmp = _tmp_sibling(destination)
        try:
            with _FFMPEG_SEMAPHORE:
                completed = subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-v",
                        "error",
                        "-ss",
                        f"{max(0.0, start):.3f}",
                        "-t",
                        f"{duration:.3f}",
                        "-i",
                        str(source),
                        "-an",
                        "-vf",
                        f"fps={fps:.5f},scale=-2:{FILMSTRIP_HEIGHT},tile={count}x1",
                        "-frames:v",
                        "1",
                        "-q:v",
                        "7",
                        str(tmp),
                    ],
                    capture_output=True,
                    timeout=120,
                    check=False,
                )
            if completed.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
                detail = completed.stderr.decode("utf-8", errors="replace").strip()[:200]
                raise MediaDerivativeError(detail or "FFmpeg не смог собрать filmstrip")
            os.replace(tmp, destination)
        except (OSError, subprocess.SubprocessError) as exc:
            raise MediaDerivativeError(f"Не удалось собрать filmstrip: {exc}") from exc
        finally:
            tmp.unlink(missing_ok=True)


def render_thumb(
    source: Path,
    *,
    time_sec: float,
    destination: Path,
    settings: Settings,
    height: int = THUMB_HEIGHT,
) -> None:
    """Render a single JPEG poster frame at `time_sec`.

    Falls back to the first frame when the requested timestamp is past EOF
    (FFmpeg exits successfully but writes nothing).
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(destination):
        if destination.is_file() and destination.stat().st_size > 0:
            return
        ffmpeg = _ffmpeg(settings)
        tmp = _tmp_sibling(destination)
        try:
            for attempt_time in (max(0.0, time_sec), 0.0):
                with _FFMPEG_SEMAPHORE:
                    completed = subprocess.run(
                        [
                            ffmpeg,
                            "-y",
                            "-v",
                            "error",
                            "-ss",
                            f"{attempt_time:.3f}",
                            "-i",
                            str(source),
                            "-frames:v",
                            "1",
                            "-vf",
                            f"scale=-2:{height}",
                            "-q:v",
                            "6",
                            str(tmp),
                        ],
                        capture_output=True,
                        timeout=60,
                        check=False,
                    )
                if (
                    completed.returncode == 0
                    and tmp.is_file()
                    and tmp.stat().st_size > 0
                ):
                    os.replace(tmp, destination)
                    return
                tmp.unlink(missing_ok=True)
            detail = completed.stderr.decode("utf-8", errors="replace").strip()[:200]
            raise MediaDerivativeError(detail or "FFmpeg не смог получить кадр превью")
        except (OSError, subprocess.SubprocessError) as exc:
            raise MediaDerivativeError(f"Не удалось получить кадр превью: {exc}") from exc
        finally:
            tmp.unlink(missing_ok=True)
