from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.lyrics.transcribe import (
    DraftTranscriber,
    FasterWhisperTranscriber,
    NBestWhisperTranscriber,
    TranscribeInput,
    TranscribeUnavailable,
    is_whisper_model_available,
)
from tests.helpers import fake_client


def test_draft_transcriber_distributes_text_lines(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path)
    doc = DraftTranscriber().transcribe(
        TranscribeInput(
            track_id="t1",
            audio_path=tmp_path / "a.wav",
            duration_sec=12.0,
            language="ru",
            sections=[{"label": "verse", "start": 0.0, "end": 6.0}, {"label": "chorus", "start": 6.0, "end": 12.0}],
            text="line one\nline two\nline three\nline four",
        ),
        settings=settings,
    )

    assert [line.text for line in doc.lines] == ["line one", "line two", "line three", "line four"]
    assert doc.lines[0].start_ms == 0
    assert doc.lines[-1].end_ms <= 12000
    assert all(b.start_ms < b.end_ms for b in doc.lines)
    assert all(b.start_ms >= a.start_ms for a, b in zip(doc.lines, doc.lines[1:], strict=False))


def _fake_whisper_modules(
    monkeypatch: pytest.MonkeyPatch, model_cls: type
) -> None:
    fake_fw = types.ModuleType("faster_whisper")
    fake_fw.WhisperModel = model_cls  # type: ignore[attr-defined]
    fake_av = types.ModuleType("av")
    fake_av.open = lambda *args, **kwargs: None  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)
    monkeypatch.setitem(sys.modules, "av", fake_av)


def test_faster_whisper_load_falls_back_to_default_hf_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    class FakeModel:
        def __init__(self, ref: str, **kwargs: Any) -> None:
            calls.append({"ref": ref, **kwargs})
            if "download_root" in kwargs:
                raise FileNotFoundError("not in workspace cache")

    _fake_whisper_modules(monkeypatch, FakeModel)
    settings = Settings(workspace_root=tmp_path, whisper_model_path="small")
    model = FasterWhisperTranscriber()._load_model(settings)

    assert isinstance(model, FakeModel)
    assert [call["ref"] for call in calls] == ["small", "small"]
    assert calls[0]["download_root"] == str(
        (tmp_path / "models" / "faster-whisper").resolve()
    )
    assert "download_root" not in calls[1]
    assert all(call["local_files_only"] is True for call in calls)


def test_faster_whisper_load_reports_missing_local_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class MissingModel:
        def __init__(self, ref: str, **kwargs: Any) -> None:
            raise FileNotFoundError(ref)

    _fake_whisper_modules(monkeypatch, MissingModel)
    settings = Settings(workspace_root=tmp_path, whisper_model_path="small")

    with pytest.raises(TranscribeUnavailable, match="small"):
        FasterWhisperTranscriber()._load_model(settings)


def test_faster_whisper_normalizes_overlapping_segments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_segments(self: Any, inp: TranscribeInput, *, settings: Settings, beam_size: int, temperature: Any) -> list[dict[str, Any]]:
        return [
            {"start": 0.0, "end": 2.0, "text": "first line", "avg_logprob": -0.2, "words": []},
            {"start": 1.8, "end": 3.0, "text": "second overlaps", "avg_logprob": -0.2, "words": []},
            {"start": 2.9, "end": 4.0, "text": "third overlaps", "avg_logprob": -0.2, "words": []},
        ]

    monkeypatch.setattr(FasterWhisperTranscriber, "_transcribe_segments", fake_segments)
    doc = FasterWhisperTranscriber().transcribe(
        TranscribeInput(track_id="t1", audio_path=tmp_path / "a.wav", duration_sec=10.0, language="ru"),
        settings=Settings(workspace_root=tmp_path),
    )

    assert [line.text for line in doc.lines] == ["first line", "second overlaps", "third overlaps"]
    assert all(b.start_ms >= a.start_ms for a, b in zip(doc.lines, doc.lines[1:], strict=False))
    assert all(b.start_ms >= a.end_ms - 50 for a, b in zip(doc.lines, doc.lines[1:], strict=False))
    assert all(line.end_ms > line.start_ms for line in doc.lines)


def test_nbest_whisper_does_not_hide_unavailable_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_load(self: Any, settings: Settings) -> Any:
        raise TranscribeUnavailable("модель Whisper не найдена")

    monkeypatch.setattr(NBestWhisperTranscriber, "_load_model", fail_load)
    inp = TranscribeInput(
        track_id="t1",
        audio_path=tmp_path / "a.wav",
        duration_sec=10.0,
        language="ru",
    )

    with pytest.raises(TranscribeUnavailable, match="модель Whisper не найдена"):
        NBestWhisperTranscriber().transcribe(inp, settings=Settings(workspace_root=tmp_path))


def test_transcribers_endpoint_reports_model_availability_from_local_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hf-cache"))
    workspace = tmp_path / "ws"
    snapshot = (
        workspace
        / "models"
        / "faster-whisper"
        / "models--Systran--faster-whisper-small"
        / "snapshots"
        / "abc123"
    )
    snapshot.mkdir(parents=True)
    (snapshot / "model.bin").write_bytes(b"local model placeholder")

    with fake_client(workspace, whisper_model_path="small") as (client, _oauth, _drive):
        payload = client.get("/api/lyrics/transcribers").json()
        items = {item["id"]: item for item in payload["items"]}
        assert items["faster-whisper"]["available"] is True
        assert items["whisper-nbest"]["available"] is True

    with fake_client(tmp_path / "empty", whisper_model_path="small") as (
        client,
        _oauth,
        _drive,
    ):
        payload = client.get("/api/lyrics/transcribers").json()
        items = {item["id"]: item for item in payload["items"]}
        assert items["faster-whisper"]["available"] is False
        assert items["whisper-nbest"]["available"] is False
        assert is_whisper_model_available(Settings(workspace_root=tmp_path / "empty", whisper_model_path="small")) is False

def test_faster_whisper_splits_overlong_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_segments(self: Any, inp: TranscribeInput, *, settings: Settings, beam_size: int, temperature: Any) -> list[dict[str, Any]]:
        return [
            {
                "start": 0.0,
                "end": 6.0,
                "text": "this is a very long lyric line that should be split into smaller chunks for readability",
                "avg_logprob": -0.2,
                "words": [
                    {"start": 0.0, "end": 0.5, "text": "this", "probability": 0.9},
                    {"start": 0.5, "end": 0.8, "text": "is", "probability": 0.9},
                    {"start": 0.8, "end": 1.0, "text": "a", "probability": 0.9},
                    {"start": 1.0, "end": 1.3, "text": "very", "probability": 0.9},
                    {"start": 1.3, "end": 1.7, "text": "long", "probability": 0.9},
                    {"start": 1.7, "end": 2.1, "text": "lyric", "probability": 0.9},
                    {"start": 2.1, "end": 2.4, "text": "line", "probability": 0.9},
                    {"start": 2.4, "end": 2.8, "text": "that", "probability": 0.9},
                    {"start": 2.8, "end": 3.2, "text": "should", "probability": 0.9},
                    {"start": 3.2, "end": 3.4, "text": "be", "probability": 0.9},
                    {"start": 3.4, "end": 3.8, "text": "split", "probability": 0.9},
                    {"start": 3.8, "end": 4.1, "text": "into", "probability": 0.9},
                    {"start": 4.1, "end": 4.6, "text": "smaller", "probability": 0.9},
                    {"start": 4.6, "end": 5.0, "text": "chunks", "probability": 0.9},
                    {"start": 5.0, "end": 5.3, "text": "for", "probability": 0.9},
                    {"start": 5.3, "end": 6.0, "text": "readability", "probability": 0.9},
                ],
            }
        ]

    monkeypatch.setattr(FasterWhisperTranscriber, "_transcribe_segments", fake_segments)
    doc = FasterWhisperTranscriber().transcribe(
        TranscribeInput(track_id="t1", audio_path=tmp_path / "a.wav", duration_sec=10.0, language="en"),
        settings=Settings(workspace_root=tmp_path),
    )

    assert len(doc.lines) >= 2
    assert all(len(line.text) <= 42 for line in doc.lines)
    assert " ".join(line.text for line in doc.lines).startswith("this is a very long")
    assert all(b.start_ms >= a.start_ms for a, b in zip(doc.lines, doc.lines[1:], strict=False))
    assert all(b.start_ms >= a.end_ms - 50 for a, b in zip(doc.lines, doc.lines[1:], strict=False))

