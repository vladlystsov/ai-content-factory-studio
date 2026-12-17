from __future__ import annotations

from app.analysis.dsp import clamp
from app.analysis.features import AudioFeatures
from app.contracts.track import KeyInfo

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# Krumhansl-Schmuckler key profiles (C major / C minor).
MAJOR_PROFILE = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR_PROFILE = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]


def _zscore(values: list[float]) -> list[float]:
    n = len(values)
    if n == 0:
        return []
    avg = sum(values) / n
    variance = sum((v - avg) ** 2 for v in values) / n
    std = variance**0.5
    if std <= 1e-12:
        return [0.0] * n
    return [(v - avg) / std for v in values]


def _correlation(a: list[float], b: list[float]) -> float:
    n = len(a)
    if n == 0 or n != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=False)) / n


def detect_key(features: AudioFeatures) -> KeyInfo | None:
    chroma = list(features.chroma)
    if sum(chroma) <= 1e-12:
        return None
    chroma_norm = _zscore(chroma)
    if all(v == 0.0 for v in chroma_norm):
        return None
    best_score = -2.0
    best_note = "C"
    best_mode = "major"
    second_score = -2.0
    for shift in range(12):
        major = _zscore([MAJOR_PROFILE[(i - shift) % 12] for i in range(12)])
        minor = _zscore([MINOR_PROFILE[(i - shift) % 12] for i in range(12)])
        score_major = _correlation(chroma_norm, major)
        score_minor = _correlation(chroma_norm, minor)
        for score, mode in ((score_major, "major"), (score_minor, "minor")):
            if score > best_score:
                second_score = best_score
                best_score = score
                best_note = NOTE_NAMES[shift]
                best_mode = mode
            elif score > second_score:
                second_score = score
    margin = max(0.0, best_score - max(second_score, 0.0))
    confidence = clamp(0.5 + 0.4 * best_score + 0.5 * margin)
    return KeyInfo(note=best_note, mode=best_mode, confidence=round(confidence, 4))
