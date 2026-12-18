from __future__ import annotations

import struct
import wave
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.media import audio_io, probe
from app.media.audio_io import AudioDecodeError, load_audio_mono
from app.media.probe import MediaProbe, parse_ffprobe_json, probe_media, probe_wav_builtin
from app.media.tools import find_ffmpeg_tool

FIXTURES = Path(__file__).parent / "fixtures"


def _write_wav(
    path: Path,
    *,
    channels: int = 1,
    sample_rate: int = 8000,
    sample_width: int = 2,
    frames: list[list[int]] | None = None,
) -> Path:
    values = frames if frames is not None else [[1000]] * 8
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        raw = bytearray()
        for frame in values:
            for value in frame:
                if sample_width == 1:
                    raw += struct.pack("<B", value)
                elif sample_width == 2:
                    raw += struct.pack("<h", value)
                elif sample_width == 3:
                    raw += int(value).to_bytes(3, "little", signed=True)
                else:
                    raw += struct.pack("<i", value)
        wf.writeframes(bytes(raw))
    return path


def test_parse_ffprobe_json_video_with_audio() -> None:
    payload: dict[str, Any] = {
        "streams": [
            {
                "codec_type": "video",
                "width": 1080,
                "height": 1920,
                "avg_frame_rate": "30000/1001",
                "duration": "18.5",
            },
            {"codec_type": "audio", "sample_rate": "44100", "channels": 2},
            {"codec_type": "data"},
        ],
        "format": {"duration": "18.52", "format_name": "mov,mp4", "bit_rate": "4500000"},
    }

    parsed = parse_ffprobe_json(payload)

    assert parsed.source == "ffprobe"
    assert parsed.duration_sec == pytest.approx(18.52)
    assert parsed.width == 1080
    assert parsed.height == 1920
    assert parsed.fps == pytest.approx(29.97)
    assert parsed.sample_rate == 44100
    assert parsed.channels == 2
    assert parsed.has_audio is True
    assert parsed.has_video is True
    assert parsed.format_name == "mov,mp4"
    assert parsed.bit_rate == 4500000


def test_parse_ffprobe_json_ignores_cover_art_and_handles_missing_fields() -> None:
    payload = {
        "streams": [
            {
                "codec_type": "video",
                "width": 500,
                "height": 500,
                "avg_frame_rate": "0/0",
                "disposition": {"attached_pic": 1},
            },
            {
                "codec_type": "audio",
                "sample_rate": "48000",
                "channels": 1,
                "duration": "12.25",
            },
        ],
        "format": {"format_name": "mp3"},
    }

    parsed = parse_ffprobe_json(payload)

    assert parsed.has_video is False
    assert parsed.width is None
    assert parsed.fps is None
    assert parsed.duration_sec == pytest.approx(12.25)
    assert parsed.sample_rate == 48000
    assert parsed.bit_rate is None


def test_parse_ffprobe_json_treats_zero_dimensions_as_unknown() -> None:
    # ffprobe >= 9 may emit a video stream with width/height 0 for a corrupt image.
    payload = {
        "streams": [{"codec_type": "video", "width": 0, "height": 0, "avg_frame_rate": "25/1"}],
        "format": {"format_name": "png_pipe"},
    }

    parsed = parse_ffprobe_json(payload)

    assert parsed.width is None
    assert parsed.height is None


def test_probe_wav_builtin_reads_click_fixture() -> None:
    wav = probe_wav_builtin(FIXTURES / "clicks.wav")

    assert wav is not None
    assert wav.source == "builtin"
    assert wav.has_audio is True
    assert wav.sample_rate == 44100
    assert wav.channels == 1
    assert wav.duration_sec == pytest.approx(12.0)


def test_probe_wav_builtin_returns_none_for_non_wav(tmp_path: Path) -> None:
    bad = tmp_path / "broken.wav"
    bad.write_bytes(b"not a wave file")

    assert probe_wav_builtin(bad) is None


def test_probe_media_without_ffprobe_uses_wav_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe, "find_ffmpeg_tool", lambda name, configured: None)
    settings = Settings(workspace_root=tmp_path / "ws", env="test")

    result = probe_media(FIXTURES / "clicks.wav", settings, kind="audio")

    assert result.source == "builtin"
    assert result.duration_sec == pytest.approx(12.0)
    assert result.warnings


def test_probe_media_without_ffprobe_keeps_hints_for_other_media(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe, "find_ffmpeg_tool", lambda name, configured: None)
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    video = probe_media(clip, settings, kind="video")
    audio = probe_media(clip, settings, kind="audio")

    assert video.source == "none"
    assert video.has_video is True
    assert video.has_audio is False
    assert audio.has_audio is True
    assert any("ffprobe" in warning for warning in video.warnings)


def test_probe_media_without_ffprobe_uses_mp4_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe, "find_ffmpeg_tool", lambda name, configured: None)
    settings = Settings(workspace_root=tmp_path / "ws", env="test")

    result = probe_media(FIXTURES / "clips" / "clip_01.mp4", settings, kind="video")

    assert result.source == "builtin"
    assert result.duration_sec == pytest.approx(4.0)
    assert (result.width, result.height) == (540, 960)
    assert result.fps == pytest.approx(30.0)
    assert result.has_video is True
    assert result.has_audio is False
    assert any("ffprobe" in warning for warning in result.warnings)


def test_probe_media_uses_ffprobe_when_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_tool = tmp_path / "ffprobe.exe"
    fake_tool.write_bytes(b"")
    monkeypatch.setattr(probe, "find_ffmpeg_tool", lambda name, configured: fake_tool)

    class _Completed:
        returncode = 0
        stdout = (
            '{"streams":[{"codec_type":"audio","sample_rate":"22050","channels":1}],'
            '"format":{"duration":"3.5","format_name":"mp3"}}'
        )

    monkeypatch.setattr(probe.subprocess, "run", lambda *args, **kwargs: _Completed())
    settings = Settings(workspace_root=tmp_path / "ws", env="test")

    result = probe_media(tmp_path / "track.mp3", settings, kind="audio")

    assert result.source == "ffprobe"
    assert result.duration_sec == pytest.approx(3.5)
    assert result.warnings == ()


def test_probe_media_falls_back_when_ffprobe_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_tool = tmp_path / "ffprobe.exe"
    fake_tool.write_bytes(b"")
    monkeypatch.setattr(probe, "find_ffmpeg_tool", lambda name, configured: fake_tool)

    class _Completed:
        returncode = 1
        stdout = ""

    monkeypatch.setattr(probe.subprocess, "run", lambda *args, **kwargs: _Completed())
    settings = Settings(workspace_root=tmp_path / "ws", env="test")

    result = probe_media(FIXTURES / "clicks.wav", settings, kind="audio")

    assert result.source == "builtin"
    assert any("ошибкой" in warning for warning in result.warnings)


def test_find_ffmpeg_tool_prefers_configured_path(tmp_path: Path) -> None:
    tool = tmp_path / "ffmpeg-custom.exe"
    tool.write_bytes(b"")

    assert find_ffmpeg_tool("ffmpeg", str(tool)) == tool


def test_find_ffmpeg_tool_returns_none_for_missing_configured_path(tmp_path: Path) -> None:
    # Explicit path that does not exist; returns None only if nothing is installed on PATH.
    missing = tmp_path / "definitely-missing-ffmpeg-binary.exe"
    result = find_ffmpeg_tool("ffmpeg-acf-nonexistent-name", str(missing))

    assert result is None


def test_load_audio_mono_decodes_16bit_wav_and_resamples(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    wav = _write_wav(
        tmp_path / "tone.wav",
        sample_rate=8000,
        frames=[[0], [16384], [32767], [32767]] * 4,
    )

    audio = load_audio_mono(wav, settings, target_sr=4000)

    assert audio.source_format == "wav"
    assert audio.sample_rate == 4000
    assert len(audio.samples) == 8
    assert audio.duration_sec == pytest.approx(0.002)
    assert audio.samples[0] == pytest.approx(0.0)
    assert audio.samples[1] == pytest.approx(32767 / 32768, abs=1e-4)
    assert max(audio.samples) > 0.9
    assert min(audio.samples) >= 0.0


def test_load_audio_mono_mixes_stereo_and_supports_sample_widths(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    stereo = _write_wav(
        tmp_path / "stereo.wav",
        channels=2,
        sample_rate=16000,
        frames=[[16384, -16384], [32767, 32767]] * 4,
    )

    decoded = load_audio_mono(stereo, settings)
    assert decoded.sample_rate == 16000
    assert decoded.samples[0] == pytest.approx(0.0, abs=1e-4)
    assert decoded.samples[1] == pytest.approx(32767 / 32768, abs=1e-4)

    for width in (1, 3, 4):
        if width == 1:
            frames = [[192], [64]] * 4
        elif width == 3:
            frames = [[4_194_304], [-4_194_304]] * 4
        else:
            frames = [[1_073_741_824], [-1_073_741_824]] * 4
        wav = _write_wav(
            tmp_path / f"w{width}.wav", sample_width=width, sample_rate=16000, frames=frames
        )
        audio = load_audio_mono(wav, settings)
        assert len(audio.samples) == 8
        assert max(audio.samples) == pytest.approx(0.5, abs=1e-3)
        assert min(audio.samples) == pytest.approx(-0.5, abs=1e-3)


def test_load_audio_mono_truncates_to_max_duration(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    wav = _write_wav(
        tmp_path / "long.wav",
        sample_rate=1000,
        frames=[[1000]] * 100,
    )

    audio = load_audio_mono(wav, settings, target_sr=1000, max_duration_sec=0.05)

    assert len(audio.samples) == 50
    assert audio.duration_sec == pytest.approx(0.05)


def test_load_audio_mono_missing_file_and_empty_wav(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "ws", env="test")

    with pytest.raises(AudioDecodeError):
        load_audio_mono(tmp_path / "absent.wav", settings)

    empty = _write_wav(tmp_path / "empty.wav", frames=[])
    with pytest.raises(AudioDecodeError):
        load_audio_mono(empty, settings)


def test_load_audio_mono_requires_ffmpeg_for_non_wav(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audio_io, "find_ffmpeg_tool", lambda name, configured: None)
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    mp3 = tmp_path / "track.mp3"
    mp3.write_bytes(b"ID3not-really-mp3")

    with pytest.raises(AudioDecodeError, match="FFmpeg"):
        load_audio_mono(mp3, settings)


def test_load_audio_mono_non_wav_via_ffmpeg_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_tool = tmp_path / "ffmpeg.exe"
    fake_tool.write_bytes(b"")
    monkeypatch.setattr(audio_io, "find_ffmpeg_tool", lambda name, configured: fake_tool)
    pcm = struct.pack("<4h", 0, 16384, -16384, 32767)

    class _Completed:
        returncode = 0
        stdout = pcm

    monkeypatch.setattr(audio_io.subprocess, "run", lambda *args, **kwargs: _Completed())
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    mp3 = tmp_path / "track.mp3"
    mp3.write_bytes(b"ID3not-really-mp3")

    audio = load_audio_mono(mp3, settings, target_sr=16000)

    assert audio.source_format == "mp3"
    assert audio.sample_rate == 16000
    assert len(audio.samples) == 4
    assert audio.duration_sec == pytest.approx(4 / 16000)


def test_load_audio_mono_ffmpeg_failure_reports_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_tool = tmp_path / "ffmpeg.exe"
    fake_tool.write_bytes(b"")
    monkeypatch.setattr(audio_io, "find_ffmpeg_tool", lambda name, configured: fake_tool)

    class _Completed:
        returncode = 1
        stdout = b""
        stderr = b"invalid data found when processing input"

    monkeypatch.setattr(audio_io.subprocess, "run", lambda *args, **kwargs: _Completed())
    settings = Settings(workspace_root=tmp_path / "ws", env="test")
    mp3 = tmp_path / "track.mp3"
    mp3.write_bytes(b"ID3not-really-mp3")

    with pytest.raises(AudioDecodeError, match="invalid data"):
        load_audio_mono(mp3, settings)


def test_media_probe_to_dict_serializes_warnings() -> None:
    item = MediaProbe(duration_sec=1.0, warnings=("w",))

    data = item.to_dict()

    assert data["warnings"] == ["w"]
    assert data["duration_sec"] == 1.0
