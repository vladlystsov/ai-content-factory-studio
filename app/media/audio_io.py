from __future__ import annotations

import array
import struct
import subprocess
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.media.tools import find_ffmpeg_tool

DEFAULT_ANALYSIS_SAMPLE_RATE = 16_000


class AudioDecodeError(RuntimeError):
    """Raised when an audio file cannot be decoded into mono PCM samples."""


@dataclass(frozen=True)
class AudioData:
    samples: list[float]
    sample_rate: int
    duration_sec: float
    source_format: str


def _resample_linear(samples: list[float], src_sr: int, dst_sr: int) -> list[float]:
    if src_sr == dst_sr or not samples:
        return samples
    ratio = src_sr / dst_sr
    out_len = max(1, int(len(samples) / ratio))
    out: list[float] = []
    last = len(samples) - 1
    for i in range(out_len):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        if idx >= last:
            out.append(samples[last])
        else:
            out.append(samples[idx] * (1.0 - frac) + samples[idx + 1] * frac)
    return out


def _read_wav_samples(path: Path) -> tuple[list[float], int]:
    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            sample_rate = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
    except (wave.Error, OSError, EOFError) as exc:
        raise AudioDecodeError(f"не удалось прочитать WAV: {exc}") from exc

    if channels <= 0 or sample_rate <= 0:
        raise AudioDecodeError("некорректные параметры WAV")
    if sample_width == 2:
        values = array.array("h")
        values.frombytes(raw[: len(raw) - (len(raw) % 2)])
        if sys.byteorder == "big":
            values.byteswap()
        mono = [max(-1.0, v / 32768.0) for v in values]
    elif sample_width == 1:
        mono = [(b - 128) / 128.0 for b in raw]
    elif sample_width == 3:
        mono = []
        for i in range(0, len(raw) - 2, 3):
            value = int.from_bytes(raw[i : i + 3], "little", signed=True)
            mono.append(max(-1.0, value / 8_388_608.0))
    elif sample_width == 4:
        count = len(raw) // 4
        mono = [max(-1.0, v / 2_147_483_648.0) for v in struct.unpack(f"<{count}i", raw[: count * 4])]
    else:
        raise AudioDecodeError(f"неподдерживаемая разрядность WAV: {sample_width * 8} бит")

    if channels > 1:
        mono = [
            sum(mono[i : i + channels]) / channels
            for i in range(0, len(mono) - channels + 1, channels)
        ]
    return mono, sample_rate


def _decode_with_ffmpeg(path: Path, settings: Settings, target_sr: int) -> list[float]:
    ffmpeg = find_ffmpeg_tool("ffmpeg", settings.ffmpeg_path)
    if ffmpeg is None:
        raise AudioDecodeError(
            f"FFmpeg не найден: декодирование {path.suffix or 'этого формата'} недоступно"
        )
    try:
        completed = subprocess.run(
            [
                str(ffmpeg),
                "-v",
                "error",
                "-i",
                str(path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(target_sr),
                "-f",
                "s16le",
                "-",
            ],
            capture_output=True,
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioDecodeError(f"FFmpeg не смог декодировать аудио: {exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise AudioDecodeError(detail or "FFmpeg вернул ошибку декодирования")
    raw = completed.stdout
    values = array.array("h")
    values.frombytes(raw[: len(raw) - (len(raw) % 2)])
    if sys.byteorder == "big":
        values.byteswap()
    return [max(-1.0, v / 32768.0) for v in values]


def load_audio_mono(
    path: Path,
    settings: Settings,
    *,
    target_sr: int = DEFAULT_ANALYSIS_SAMPLE_RATE,
    max_duration_sec: float | None = None,
) -> AudioData:
    """Decode an audio file into mono float samples at `target_sr`.

    WAV is decoded with the stdlib (no FFmpeg required); other formats go through FFmpeg.
    """
    if not path.is_file():
        raise AudioDecodeError(f"файл не найден: {path.name}")

    header = path.read_bytes()[:12] if path.stat().st_size >= 12 else b""
    is_wav = header[:4] == b"RIFF" and header[8:12] == b"WAVE"
    if is_wav:
        try:
            samples, sr = _read_wav_samples(path)
            format_name = "wav"
        except AudioDecodeError:
            # Unsupported WAV variant (e.g. float32). Fall back to FFmpeg when available.
            samples = _decode_with_ffmpeg(path, settings, target_sr)
            sr = target_sr
            format_name = "wav"
    else:
        samples = _decode_with_ffmpeg(path, settings, target_sr)
        sr = target_sr
        format_name = path.suffix.lower().lstrip(".") or "audio"

    if max_duration_sec is not None and max_duration_sec > 0:
        limit = int(max_duration_sec * sr)
        if len(samples) > limit:
            samples = samples[:limit]

    if sr != target_sr:
        samples = _resample_linear(samples, sr, target_sr)
        sr = target_sr

    duration = len(samples) / sr if sr else 0.0
    if not samples or duration <= 0:
        raise AudioDecodeError("аудиодорожка пустая")
    return AudioData(
        samples=samples, sample_rate=sr, duration_sec=duration, source_format=format_name
    )
