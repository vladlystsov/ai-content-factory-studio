from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class CutPlan:
    """Frame-accurate cut plan relative to the start of a fragment."""

    fps: int
    fragment_start: float
    fragment_end: float
    total_frames: int
    cuts_frames: tuple[int, ...]
    cut_times: tuple[float, ...]
    beat_cut_times: tuple[float, ...]

    @property
    def duration_sec(self) -> float:
        return self.total_frames / self.fps

    @property
    def segments_frames(self) -> tuple[int, ...]:
        return tuple(b - a for a, b in zip(self.cuts_frames, self.cuts_frames[1:], strict=False))

    @property
    def cuts_abs(self) -> tuple[float, ...]:
        return tuple(self.fragment_start + t for t in self.cut_times)

    def to_dict(self) -> dict:
        return {
            "fps": self.fps,
            "fragment_start": self.fragment_start,
            "fragment_end": self.fragment_end,
            "total_frames": self.total_frames,
            "duration_sec": self.duration_sec,
            "cuts_frames": list(self.cuts_frames),
            "cut_times": list(self.cut_times),
            "cuts_abs": list(self.cuts_abs),
            "beat_cut_times": list(self.beat_cut_times),
        }


def snap_to_frame(t: float, fps: int) -> float:
    """Snap a time in seconds to the nearest frame boundary."""
    if fps <= 0:
        raise ValueError("fps must be positive")
    return round(t * fps) / fps


def beat_cuts_between(
    beat_times: Sequence[float],
    fragment_start: float,
    fragment_end: float,
    beats_per_cut: int = 4,
) -> list[float]:
    """Return beat-aligned cut times strictly inside a fragment.

    Cuts are taken every `beats_per_cut` beats, anchored to the first beat at or
    after the fragment start. The fragment start/end themselves are not included.
    """
    if beats_per_cut < 1:
        raise ValueError("beats_per_cut must be >= 1")
    if fragment_end <= fragment_start:
        raise ValueError("fragment_end must be greater than fragment_start")

    beats = sorted({float(b) for b in beat_times if b >= 0})
    if not beats:
        return []

    anchor_idx = bisect_left(beats, fragment_start - 1e-9)
    if anchor_idx >= len(beats):
        return []

    cuts: list[float] = []
    idx = anchor_idx + beats_per_cut
    while idx < len(beats):
        beat = beats[idx]
        if beat >= fragment_end - 1e-9:
            break
        cuts.append(beat)
        idx += beats_per_cut
    return cuts


def build_cut_plan(
    beat_times: Sequence[float],
    fragment_start: float,
    fragment_end: float,
    *,
    fps: int = 30,
    beats_per_cut: int = 4,
    min_segment_sec: float = 0.6,
) -> CutPlan:
    """Build beat-aligned, frame-quantized cuts for a fragment.

    Unlike the legacy CLI implementation, the tail is never padded with a fixed
    `seg_len_target` interval: if the last beat cut would leave a too-short tail,
    that cut is dropped and the last segment simply extends to the fragment end.
    """
    if fps < 1:
        raise ValueError("fps must be >= 1")
    if beats_per_cut < 1:
        raise ValueError("beats_per_cut must be >= 1")
    if min_segment_sec < 0:
        raise ValueError("min_segment_sec must be >= 0")
    if fragment_end <= fragment_start:
        raise ValueError("fragment_end must be greater than fragment_start")

    total_frames = round((fragment_end - fragment_start) * fps)
    if total_frames < 2:
        raise ValueError("fragment is too short for at least two frames")

    min_frames = max(1, round(min_segment_sec * fps))
    if total_frames < min_frames * 2:
        return CutPlan(
            fps=fps,
            fragment_start=fragment_start,
            fragment_end=fragment_end,
            total_frames=total_frames,
            cuts_frames=(0, total_frames),
            cut_times=(0.0, total_frames / fps),
            beat_cut_times=(),
        )

    candidates = beat_cuts_between(
        beat_times, fragment_start, fragment_end, beats_per_cut=beats_per_cut
    )

    # Drop candidates too close to the fragment start, each other, or the end.
    kept_beats: list[float] = []
    last_time = fragment_start
    for beat in candidates:
        if beat - last_time < min_segment_sec - 1e-9:
            continue
        if fragment_end - beat < min_segment_sec - 1e-9:
            continue
        kept_beats.append(beat)
        last_time = beat

    # Quantize to frames while preserving minimum segment lengths.
    interior_frames: list[int] = []
    beat_cut_times: list[float] = []
    last_frame = 0
    for beat in kept_beats:
        frame = round((beat - fragment_start) * fps)
        if frame - last_frame < min_frames:
            continue
        if total_frames - frame < min_frames:
            continue
        if frame <= last_frame or frame >= total_frames:
            continue
        interior_frames.append(frame)
        beat_cut_times.append(beat - fragment_start)
        last_frame = frame

    frames = (0, *interior_frames, total_frames)
    return CutPlan(
        fps=fps,
        fragment_start=fragment_start,
        fragment_end=fragment_end,
        total_frames=total_frames,
        cuts_frames=frames,
        cut_times=tuple(round(frame / fps, 6) for frame in frames),
        beat_cut_times=tuple(round(t, 6) for t in beat_cut_times),
    )


def snap_fragment_to_beat(
    beat_times: Iterable[float],
    start: float,
    end: float,
    *,
    fps: int | None = None,
    max_shift_sec: float = 0.15,
) -> tuple[float, float]:
    """Shift a fragment window so its start lands on the nearest beat.

    The duration is preserved. If no beat is close enough, the window is returned
    unchanged (optionally frame-snapped when `fps` is provided).
    """
    if end <= start:
        raise ValueError("end must be greater than start")
    if max_shift_sec < 0:
        raise ValueError("max_shift_sec must be >= 0")

    duration = end - start
    beats = sorted(float(b) for b in beat_times)
    new_start = start
    if beats:
        nearest = min(beats, key=lambda b: abs(b - start))
        if abs(nearest - start) <= max_shift_sec + 1e-9:
            new_start = max(0.0, nearest)

    new_end = new_start + duration
    if fps is not None:
        new_start = snap_to_frame(new_start, fps)
        snapped_duration = max(1, round(duration * fps)) / fps
        new_end = snap_to_frame(new_start + snapped_duration, fps)
    return new_start, new_end
