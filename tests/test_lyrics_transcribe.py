from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.lyrics.transcribe import DraftTranscriber, TranscribeInput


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
