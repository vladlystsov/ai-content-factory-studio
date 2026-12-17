from __future__ import annotations

import math
from dataclasses import dataclass

from app.analysis.dsp import clamp, fft, hann_window, mean, percentile
from app.media.audio_io import AudioData

FFT_SIZE = 512
HOP_SIZE = 256
MIN_CHROMA_HZ = 65.0
MAX_CHROMA_HZ = 2000.0


@dataclass(frozen=True)
class AudioFeatures:
    """Frame-level features extracted once and reused by every analysis stage."""

    sample_rate: int
    duration_sec: float
    hop_sec: float
    rms_curve: tuple[float, ...]
    onset_env: tuple[float, ...]
    centroid_hz: tuple[float, ...]
    flatness: tuple[float, ...]
    low_energy: tuple[float, ...]
    mid_energy: tuple[float, ...]
    high_energy: tuple[float, ...]
    chroma: tuple[float, ...]
    vocal_band_ratio: float
    spectral_centroid: float
    brightness: float
    percussiveness: float
    flatness_mean: float
    energy_mean: float
    energy_peak: float


def extract_features(audio: AudioData) -> AudioFeatures:
    samples = audio.samples
    sr = audio.sample_rate
    n_fft = FFT_SIZE
    hop = HOP_SIZE
    window = hann_window(n_fft)

    count = len(samples)
    frame_starts = [0] if count <= n_fft else list(range(0, count - n_fft + 1, hop))

    rms_curve: list[float] = []
    onset_env: list[float] = []
    centroid_hz: list[float] = []
    flatness: list[float] = []
    low_energy: list[float] = []
    mid_energy: list[float] = []
    high_energy: list[float] = []
    chroma_acc = [0.0] * 12

    bin_count = n_fft // 2 + 1
    bin_freqs = [k * sr / n_fft for k in range(bin_count)]
    low_limit = 200.0
    mid_low = 300.0
    mid_high = 3400.0
    high_start = 4000.0
    # Precompute chroma pitch class per bin (None outside the chroma band).
    chroma_bins: list[tuple[int, int]] = []
    for k, freq in enumerate(bin_freqs):
        if MIN_CHROMA_HZ <= freq <= MAX_CHROMA_HZ:
            midi = 69.0 + 12.0 * math.log2(freq / 440.0)
            chroma_bins.append((k, int(round(midi)) % 12))

    prev_mag = [0.0] * bin_count
    centroid_weighted_sum = 0.0
    centroid_weight_total = 0.0
    for start in frame_starts:
        frame = samples[start : start + n_fft]
        if len(frame) < n_fft:
            frame = frame + [0.0] * (n_fft - len(frame))
        sum_sq = 0.0
        for value in frame:
            sum_sq += value * value
        rms_curve.append(math.sqrt(sum_sq / n_fft))

        spectrum = fft(
            [complex(frame[i] * window[i], 0.0) for i in range(n_fft)]
        )
        magnitude = [0.0] * bin_count
        for k in range(bin_count):
            c = spectrum[k]
            magnitude[k] = math.sqrt(c.real * c.real + c.imag * c.imag)

        flux = 0.0
        for k in range(1, bin_count):
            diff = magnitude[k] - prev_mag[k]
            if diff > 0:
                flux += diff
        onset_env.append(flux)
        prev_mag = magnitude

        total_mag = 0.0
        weighted = 0.0
        for k in range(1, bin_count):
            magnitude_k = magnitude[k]
            total_mag += magnitude_k
            weighted += magnitude_k * bin_freqs[k]
        frame_centroid = weighted / total_mag if total_mag > 1e-12 else 0.0
        centroid_hz.append(frame_centroid)
        if total_mag > 1e-12:
            centroid_weighted_sum += frame_centroid * total_mag
            centroid_weight_total += total_mag

        # Spectral flatness over 100 Hz .. 6 kHz.
        log_sum = 0.0
        power_sum = 0.0
        power_count = 0
        low = 0.0
        mid = 0.0
        high = 0.0
        for k in range(1, bin_count):
            freq = bin_freqs[k]
            power = magnitude[k] * magnitude[k]
            if 100.0 <= freq <= 6000.0:
                log_sum += math.log(power + 1e-12)
                power_sum += power
                power_count += 1
            if freq < low_limit:
                low += power
            if mid_low <= freq <= mid_high:
                mid += power
            if freq > high_start:
                high += power
        if power_count and power_sum > 1e-12:
            geo = math.exp(log_sum / power_count)
            flat = geo / (power_sum / power_count)
        else:
            flat = 0.0
        flatness.append(clamp(flat))
        low_energy.append(low)
        mid_energy.append(mid)
        high_energy.append(high)
        for k, pitch_class in chroma_bins:
            chroma_acc[pitch_class] += magnitude[k] * magnitude[k]

    total_low = sum(low_energy)
    total_mid = sum(mid_energy)
    total_high = sum(high_energy)
    total_band = total_low + total_mid + total_high
    vocal_band_ratio = total_mid / total_band if total_band > 1e-12 else 0.0

    chroma_sum = sum(chroma_acc)
    if chroma_sum > 1e-12:
        chroma = tuple(value / chroma_sum for value in chroma_acc)
    else:
        chroma = tuple(0.0 for _ in range(12))

    if centroid_weight_total > 1e-12:
        centroid_mean = centroid_weighted_sum / centroid_weight_total
    else:
        centroid_mean = mean(centroid_hz)
    brightness = clamp(centroid_mean / 5000.0)
    flux_mean = mean(onset_env)
    rms_mean = mean(rms_curve)
    flux_peak = percentile(onset_env, 0.9)
    flux_median = percentile(onset_env, 0.5)
    contrast = 0.0
    if flux_peak > 1e-9:
        contrast = clamp((flux_peak - flux_median) / flux_peak)
    transient_ratio = flux_mean / (rms_mean + 1e-6)
    percussiveness = clamp(0.55 * contrast + 0.45 * clamp(transient_ratio * 3.0))

    return AudioFeatures(
        sample_rate=sr,
        duration_sec=audio.duration_sec,
        hop_sec=hop / sr,
        rms_curve=tuple(rms_curve),
        onset_env=tuple(onset_env),
        centroid_hz=tuple(centroid_hz),
        flatness=tuple(flatness),
        low_energy=tuple(low_energy),
        mid_energy=tuple(mid_energy),
        high_energy=tuple(high_energy),
        chroma=chroma,
        vocal_band_ratio=vocal_band_ratio,
        spectral_centroid=centroid_mean,
        brightness=brightness,
        percussiveness=percussiveness,
        flatness_mean=mean(flatness),
        energy_mean=rms_mean,
        energy_peak=max(rms_curve) if rms_curve else 0.0,
    )
