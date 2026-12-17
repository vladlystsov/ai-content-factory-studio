from __future__ import annotations

from app.analysis.beats import BeatGrid
from app.analysis.dsp import clamp, mean
from app.analysis.features import AudioFeatures
from app.contracts.track import EnergyCurvePoint, EnergyInfo, Section

MAX_SECTIONS = 12


def _window_energies(features: AudioFeatures, window_sec: float) -> list[tuple[float, float]]:
    """Return normalized (time_sec, value) energy points."""
    rms = features.rms_curve
    hop = features.hop_sec
    duration = features.duration_sec
    if not rms or duration <= 0:
        return []
    window_frames = max(1, int(round(window_sec / hop)))
    raw: list[float] = []
    times: list[float] = []
    start = 0
    while start < len(rms):
        chunk = rms[start : start + window_frames]
        if not chunk:
            break
        value = sum(chunk) / len(chunk)
        raw.append(value)
        times.append(round(min(duration, start * hop), 3))
        start += window_frames
    peak = max(raw) if raw else 0.0
    if peak <= 1e-12:
        return [(t, 0.0) for t in times]
    return [(t, clamp(v / peak)) for t, v in zip(times, raw, strict=False)]


def build_energy_info(features: AudioFeatures) -> EnergyInfo:
    duration = features.duration_sec
    window_sec = 0.5 if duration <= 60 else 1.0
    points = _window_energies(features, window_sec)
    curve = [EnergyCurvePoint(t=t, v=round(v, 4)) for t, v in points]
    if not curve:
        return EnergyInfo(mean=0.0, curve=[], peak=0.0)
    values = [p.v for p in curve]
    return EnergyInfo(
        mean=round(mean(values), 4),
        curve=curve,
        peak=round(max(values), 4),
    )


def _section_bounds(
    features: AudioFeatures, grid: BeatGrid
) -> list[tuple[float, float]]:
    duration = features.duration_sec
    bar_sec = 4.0 * 60.0 / grid.bpm if grid.beat_times and grid.bpm > 0 else 8.0
    total_bars = max(1, int(duration / bar_sec))
    bars_per_section = 4 if total_bars >= 12 else 2 if total_bars >= 4 else 1
    while total_bars / bars_per_section > MAX_SECTIONS:
        bars_per_section += 1
    step = bar_sec * bars_per_section
    boundary_values: list[float] = [0.0]
    t = step
    while t < duration - max(0.75, step * 0.25):
        boundary_values.append(round(t, 4))
        t += step
    boundary_values.append(round(duration, 4))
    bounds: list[tuple[float, float]] = []
    for start, end in zip(boundary_values, boundary_values[1:], strict=False):
        if end > start + 1e-6:
            bounds.append((start, end))
    return bounds or [(0.0, round(duration, 4))]


def _mean_rms_in_range(features: AudioFeatures, start: float, end: float) -> float:
    rms = features.rms_curve
    if not rms:
        return 0.0
    hop = features.hop_sec
    lo = max(0, int(round(start / hop)))
    hi = min(len(rms), max(lo + 1, int(round(end / hop))))
    chunk = rms[lo:hi]
    return sum(chunk) / len(chunk) if chunk else 0.0


def detect_sections(features: AudioFeatures, grid: BeatGrid) -> list[Section]:
    bounds = _section_bounds(features, grid)
    if len(bounds) == 1:
        return [
            Section(
                start=bounds[0][0],
                end=bounds[0][1],
                label="full",
                confidence=0.6,
            )
        ]

    raw_energies = [_mean_rms_in_range(features, start, end) for start, end in bounds]
    overall = mean(raw_energies)
    if overall <= 1e-12:
        relatives = [1.0] * len(bounds)
    else:
        relatives = [value / overall for value in raw_energies]
    highest = max(range(len(bounds)), key=lambda i: relatives[i])

    sections: list[Section] = []
    count = len(bounds)
    for index, (start, end) in enumerate(bounds):
        relative = relatives[index]
        if index == 0 and relative < 0.85:
            label = "intro"
        elif index == count - 1 and relative < 0.85:
            label = "outro"
        elif index == highest and highest not in (0, count - 1):
            label = "drop" if relative > 1.25 and features.percussiveness > 0.7 else "chorus"
        elif index == highest and count > 1 and relative >= 0.85:
            label = "chorus"
        elif index not in (0, count - 1) and relative < 0.75:
            label = "bridge"
        else:
            label = "verse"
        contrast = min(1.0, abs(relative - 1.0))
        confidence = clamp(0.55 + 0.35 * contrast)
        if index == highest:
            confidence = clamp(confidence + 0.1)
        sections.append(
            Section(
                start=round(start, 4),
                end=round(end, 4),
                label=label,
                confidence=round(confidence, 4),
            )
        )
    return sections
