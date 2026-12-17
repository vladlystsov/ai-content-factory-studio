from __future__ import annotations

import json
import wave
from pathlib import Path

from app.contracts import ProjectManifest
from app.lyrics.lrc import read_lrc_file

FIXTURES = Path(__file__).parent / "fixtures"


def test_fixture_files_exist() -> None:
    assert (FIXTURES / "clicks.wav").is_file()
    assert (FIXTURES / "sample.lrc").is_file()
    assert (FIXTURES / "project.sample.json").is_file()
    assert (FIXTURES / "fixtures.json").is_file()


def test_click_track_is_valid_wav() -> None:
    with wave.open(str(FIXTURES / "clicks.wav"), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 44_100
        assert wf.getsampwidth() == 2
        assert wf.getnframes() == 12 * 44_100


def test_fixture_meta_matches_click_track() -> None:
    meta = json.loads((FIXTURES / "fixtures.json").read_text(encoding="utf-8"))

    assert meta["bpm"] == 120.0
    assert meta["beat_offset_sec"] == 0.13
    assert meta["beats"][0] == 0.13
    assert meta["beats"][1] == 0.63
    assert abs((meta["beats"][1] - meta["beats"][0]) - 0.5) < 1e-9


def test_fixture_project_is_valid_manifest() -> None:
    payload = json.loads((FIXTURES / "project.sample.json").read_text(encoding="utf-8"))
    manifest = ProjectManifest.model_validate(payload)

    assert manifest.track is not None
    assert manifest.track.bpm == 120.0
    assert manifest.assets[0].kind == "audio"


def test_sample_lrc_parses() -> None:
    doc = read_lrc_file(FIXTURES / "sample.lrc")

    assert len(doc.lines) == 4
    assert doc.lines[0].text == "первая строка"
