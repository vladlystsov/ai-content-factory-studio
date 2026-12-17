from __future__ import annotations

from app.analysis.dsp import clamp, mean
from app.analysis.features import AudioFeatures
from app.contracts.track import VocalInfo


def detect_vocals(features: AudioFeatures) -> VocalInfo:
    """Heuristic vocal-presence estimate (no ML model required).

    Vocals occupy the 300–3400 Hz band with a relatively flat spectrum and a
    syllabic amplitude modulation. Pure tones/click tracks score near zero.
    """
    if features.energy_peak <= 1e-6:
        return VocalInfo(present=False, density=0.0)

    band_factor = clamp((features.vocal_band_ratio - 0.2) / 0.5)
    spectral_factor = clamp(features.flatness_mean / 0.3)
    mid = list(features.mid_energy)
    if mid:
        avg = mean(mid)
        modulation = 0.0
        if avg > 1e-12:
            window = max(1, int(round(0.5 / features.hop_sec)))
            values: list[float] = []
            for start in range(0, len(mid), window):
                chunk = mid[start : start + window]
                if chunk:
                    values.append(sum(chunk) / len(chunk))
            avg_w = mean(values) + 1e-12
            variance = sum((v - avg_w) ** 2 for v in values) / max(1, len(values))
            modulation = clamp((variance**0.5) / avg_w)
    else:
        modulation = 0.0

    score = band_factor * spectral_factor * (0.55 + 0.45 * modulation)
    present = score >= 0.3
    density = clamp(score if present else score * 0.5)
    return VocalInfo(present=present, density=round(density, 4))
