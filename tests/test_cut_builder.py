from __future__ import annotations

import pytest

from app.media.cut_builder import (
    beat_cuts_between,
    build_cut_plan,
    snap_fragment_to_beat,
    snap_to_frame,
)


def click_beats(offset: float = 0.13, bpm: float = 120.0, count: int = 40) -> list[float]:
    step = 60.0 / bpm
    return [round(offset + step * i, 6) for i in range(count)]


def test_cuts_are_beat_aligned_and_frame_quantized() -> None:
    beats = click_beats()
    plan = build_cut_plan(beats, 1.13, 9.13, fps=30, beats_per_cut=4)

    assert plan.cuts_frames == (0, 60, 120, 180, 240)
    assert plan.cut_times == (0.0, 2.0, 4.0, 6.0, 8.0)
    assert plan.beat_cut_times == (2.0, 4.0, 6.0)
    assert plan.segments_frames == (60, 60, 60, 60)
    assert plan.duration_sec == 8.0


def test_tail_is_dropped_not_padded_when_too_short() -> None:
    beats = click_beats()
    plan = build_cut_plan(beats, 1.13, 7.6, fps=30, beats_per_cut=4, min_segment_sec=0.6)

    assert plan.total_frames == 194
    assert plan.cuts_frames == (0, 60, 120, 194)
    assert plan.beat_cut_times == (2.0, 4.0)
    assert all(seg >= 18 for seg in plan.segments_frames)


def test_non_beat_fragment_start_quantizes_within_half_frame() -> None:
    beats = click_beats()
    plan = build_cut_plan(beats, 1.0, 9.0, fps=30, beats_per_cut=4)

    assert plan.cuts_frames[0] == 0
    assert plan.cuts_frames[-1] == 240
    assert plan.beat_cut_times == pytest.approx((2.13, 4.13, 6.13))
    for frame, beat_rel in zip(plan.cuts_frames[1:-1], plan.beat_cut_times, strict=True):
        assert abs(frame / 30 - beat_rel) <= 0.5 / 30 + 1e-9
        assert plan.fragment_start + frame / 30 == pytest.approx(1.0 + beat_rel, abs=0.5 / 30 + 1e-9)


def test_no_beats_falls_back_to_single_segment() -> None:
    plan = build_cut_plan([], 0.0, 5.0, fps=30)

    assert plan.cuts_frames == (0, 150)
    assert plan.cut_times == (0.0, 5.0)
    assert plan.beat_cut_times == ()


def test_too_short_fragment_is_single_segment() -> None:
    plan = build_cut_plan(click_beats(), 1.13, 1.5, fps=30, min_segment_sec=0.6)

    assert plan.cuts_frames[0] == 0
    assert plan.cuts_frames[-1] == plan.total_frames
    assert len(plan.cuts_frames) == 2


def test_beat_cuts_between_skips_fragment_end() -> None:
    assert beat_cuts_between([0.0, 0.5, 1.0, 1.5], 0.0, 1.5, beats_per_cut=2) == [1.0]


def test_snap_fragment_to_beat_preserves_duration() -> None:
    beats = click_beats()
    start, end = snap_fragment_to_beat(beats, 1.20, 5.20)

    assert start == pytest.approx(1.13)
    assert end == pytest.approx(5.13)


def test_snap_fragment_to_beat_ignores_distant_beat() -> None:
    beats = click_beats()
    start, end = snap_fragment_to_beat(beats, 1.30, 5.30, max_shift_sec=0.15, fps=30)

    assert start == pytest.approx(round(1.30 * 30) / 30)
    assert end == pytest.approx(start + 4.0)


def test_snap_to_frame_rejects_bad_fps() -> None:
    with pytest.raises(ValueError):
        snap_to_frame(1.0, 0)
