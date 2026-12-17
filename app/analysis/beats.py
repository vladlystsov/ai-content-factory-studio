from __future__ import annotations

import math
from dataclasses import dataclass

from app.analysis.dsp import clamp, mean, percentile
from app.analysis.features import AudioFeatures

MIN_BPM = 70.0
MAX_BPM = 180.0
TEMPO_CENTER = 120.0
TEMPO_PRIOR_SIGMA = 0.6


@dataclass(frozen=True)
class BeatGrid:
    bpm: float
    beat_times: tuple[float, ...]
    downbeats: tuple[float, ...]
    confidence: float
    period_sec: float


def _interp(values: list[float], position: float) -> float:
    if not values:
        return 0.0
    if position <= 0:
        return values[0]
    last = len(values) - 1
    if position >= last:
        return values[last]
    idx = int(position)
    frac = position - idx
    return values[idx] * (1.0 - frac) + values[idx + 1] * frac


def _autocorrelation(values: list[float], max_lag: int) -> list[float]:
    n = len(values)
    max_lag = min(max_lag, n - 1)
    result = [0.0] * (max_lag + 1)
    total = sum(v * v for v in values)
    if total <= 1e-12:
        return result
    for lag in range(1, max_lag + 1):
        window = n - lag
        if window <= 0:
            break
        numerator = 0.0
        for i in range(window):
            numerator += values[i] * values[i + lag]
        result[lag] = numerator / total
    return result


def _tempo_score(
    bpm: float,
    hop_sec: float,
    ac: list[float],
) -> float:
    period_frames = 60.0 / (bpm * hop_sec)
    raw = 0.0
    for k in range(1, 5):
        raw += _interp(ac, period_frames * k) / k
    prior = math.exp(-0.5 * (math.log(bpm / TEMPO_CENTER) / TEMPO_PRIOR_SIGMA) ** 2)
    return raw * prior


def _fit_grid(
    onset: list[float],
    hop_sec: float,
    duration: float,
    period_sec: float,
    offset_sec: float,
) -> tuple[float, float, float]:
    """Snap an initial grid to onset peaks and fit (bpm, offset, confidence)."""
    if not onset:
        return 60.0 / period_sec, offset_sec, 0.0
    max_onset = max(onset)
    if max_onset <= 1e-12:
        return 60.0 / period_sec, offset_sec, 0.0
    peak_floor = 0.2 * max_onset
    window_frames = max(1, int(round(0.12 * period_sec / hop_sec)))

    points: list[tuple[int, float]] = []
    k = 0
    while True:
        expected = offset_sec + k * period_sec
        if expected > duration + period_sec:
            break
        center = int(round(expected / hop_sec))
        lo = max(0, center - window_frames)
        hi = min(len(onset) - 1, center + window_frames)
        if hi >= lo:
            best_idx = max(range(lo, hi + 1), key=lambda i: onset[i])
            if onset[best_idx] >= peak_floor:
                y0 = onset[best_idx - 1] if best_idx > 0 else onset[best_idx]
                y1 = onset[best_idx]
                y2 = onset[best_idx + 1] if best_idx + 1 < len(onset) else onset[best_idx]
                denominator = y0 - 2.0 * y1 + y2
                delta = 0.0
                if abs(denominator) > 1e-12:
                    delta = clamp(0.5 * (y0 - y2) / denominator, -0.5, 0.5)
                if 0 <= expected <= duration + period_sec:
                    points.append((k, (best_idx + delta) * hop_sec))
        k += 1

    if len(points) < 4:
        return 60.0 / period_sec, offset_sec, clamp(0.3 + len(points) * 0.05)

    n = len(points)
    sum_k = sum(p[0] for p in points)
    sum_t = sum(p[1] for p in points)
    sum_kk = sum(p[0] * p[0] for p in points)
    sum_kt = sum(p[0] * p[1] for p in points)
    denominator = n * sum_kk - sum_k * sum_k
    if abs(denominator) < 1e-12:
        return 60.0 / period_sec, offset_sec, 0.3
    slope = (n * sum_kt - sum_k * sum_t) / denominator
    intercept = (sum_t - slope * sum_k) / n
    if slope <= 0:
        return 60.0 / period_sec, offset_sec, 0.3
    fitted_bpm = 60.0 / slope
    residuals = [abs(p[1] - (intercept + slope * p[0])) for p in points]
    mean_residual = mean(residuals)
    tightness = clamp(1.0 - mean_residual / (0.4 * slope))
    return fitted_bpm, intercept, tightness


def detect_beats(features: AudioFeatures) -> BeatGrid:
    duration = features.duration_sec
    hop_sec = features.hop_sec
    onset = list(features.onset_env)
    if len(onset) < 8 or features.energy_peak <= 1e-6:
        return BeatGrid(bpm=120.0, beat_times=(), downbeats=(), confidence=0.0, period_sec=0.5)

    baseline = percentile(onset, 0.5)
    onset = [max(0.0, value - baseline) for value in onset]
    peak = max(onset)
    if peak <= 1e-9:
        return BeatGrid(bpm=120.0, beat_times=(), downbeats=(), confidence=0.0, period_sec=0.5)
    onset = [value / peak for value in onset]

    max_period_frames = 60.0 / (MIN_BPM * hop_sec)
    max_lag = int(math.ceil(max_period_frames * 4)) + 2
    ac = _autocorrelation(onset, max_lag)

    best_bpm = TEMPO_CENTER
    best_score = -1.0
    steps = int((MAX_BPM - MIN_BPM) / 0.5) + 1
    for i in range(steps):
        bpm = MIN_BPM + i * 0.5
        score = _tempo_score(bpm, hop_sec, ac)
        if score > best_score:
            best_score = score
            best_bpm = bpm

    # Fine refinement around the coarse winner.
    fine_best = best_bpm
    fine_score = best_score
    for i in range(-30, 31):
        bpm = best_bpm + i * 0.05
        if bpm < MIN_BPM or bpm > MAX_BPM:
            continue
        score = _tempo_score(bpm, hop_sec, ac)
        if score > fine_score:
            fine_score = score
            fine_best = bpm
    best_bpm = fine_best
    period_frames = 60.0 / (best_bpm * hop_sec)

    # Comb search for the beat phase.
    comb_steps = max(1, int(round(period_frames * 4)))
    best_phase = 0.0
    best_phase_score = -1.0
    for step in range(comb_steps):
        phase = step / 4.0
        score = 0.0
        pos = phase
        while pos < len(onset):
            score += _interp(onset, pos)
            pos += period_frames
        if score > best_phase_score:
            best_phase_score = score
            best_phase = phase

    offset_sec = (best_phase % period_frames) * hop_sec
    period_sec = 60.0 / best_bpm
    fitted_bpm, fitted_offset, tightness = _fit_grid(
        onset, hop_sec, duration, period_sec, offset_sec
    )
    if not (MIN_BPM * 0.5 <= fitted_bpm <= MAX_BPM * 1.5):
        fitted_bpm, fitted_offset = best_bpm, offset_sec
    period_sec = 60.0 / fitted_bpm

    # Bring the first beat into [0, period).
    offset = fitted_offset % period_sec
    if offset > period_sec / 2.0 and offset > 0.05:
        # Negative k is valid; start with the earliest non-negative beat.
        pass
    beat_times: list[float] = []
    t = offset
    while t < 0:
        t += period_sec
    while t <= duration - 0.02 + 1e-9:
        beat_times.append(round(t, 4))
        t += period_sec
    # Ensure strict monotonicity after rounding.
    cleaned: list[float] = []
    for value in beat_times:
        if not cleaned or value > cleaned[-1] + 1e-4:
            cleaned.append(value)
    beat_times = cleaned

    # Downbeats: pick the 4-beat phase with the strongest accent (RMS right after beat).
    downbeats: list[float] = []
    if beat_times:
        accents: list[float] = []
        rms = features.rms_curve
        for beat in beat_times:
            start = int(round(beat / hop_sec))
            end = min(len(rms), start + max(1, int(round(0.08 / hop_sec))))
            accents.append(max(rms[start:end]) if start < len(rms) and end > start else 0.0)
        if len(beat_times) >= 4:
            phase_scores = [sum(accents[p::4]) for p in range(4)]
            accent_phase = max(range(4), key=lambda p: phase_scores[p])
            downbeats = beat_times[accent_phase::4]
            accent_mean = mean(accents) + 1e-9
            accent_ratio = clamp((max(phase_scores) / 4.0) / accent_mean - 1.0)
        else:
            downbeats = beat_times[:1]
            accent_ratio = 0.0
    else:
        accent_ratio = 0.0

    confidence = clamp(0.5 * clamp(fine_score) + 0.3 * tightness + 0.2 * accent_ratio)
    return BeatGrid(
        bpm=round(fitted_bpm, 3),
        beat_times=tuple(beat_times),
        downbeats=tuple(downbeats),
        confidence=round(confidence, 4),
        period_sec=period_sec,
    )
