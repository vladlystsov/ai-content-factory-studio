from __future__ import annotations

import json
from pathlib import Path

from app.media.cut_builder import build_cut_plan

FIXTURES = Path(__file__).parent / "fixtures"


def test_click_track_fixture_produces_beat_aligned_plan() -> None:
    meta = json.loads((FIXTURES / "fixtures.json").read_text(encoding="utf-8"))
    beats = meta["beats"]

    # 24 beats at 120 BPM starting at 0.13 s -> fragment 0.13..8.13 is 8 seconds.
    plan = build_cut_plan(beats, 0.13, 8.13, fps=30, beats_per_cut=4)

    assert plan.cuts_frames == (0, 60, 120, 180, 240)
    assert plan.cut_times == (0.0, 2.0, 4.0, 6.0, 8.0)
    assert plan.beat_cut_times == (2.0, 4.0, 6.0)
    assert plan.cut_times[1:-1] == plan.beat_cut_times
