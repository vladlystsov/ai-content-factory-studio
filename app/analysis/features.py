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


def _extract_features_numpy(audio: AudioData) -> AudioFeatures:
    """Vectorized feature extraction used when numpy is installed (optional dependency)."""
    import numpy as np  # type: ignore[import-not-found]

    sr = audio.sample_rate
    n_fft = FFT_SIZE
    hop = HOP_SIZE
    bin_count = n_fft // 2 + 1
    samples = np.asarray(audio.samples, dtype=np.float64)
    window = np.asarray(hann_window(n_fft), dtype=np.float64)

    if len(samples) <= n_fft:
        padded = np.zeros(n_fft, dtype=np.float64)
        padded[: len(samples)] = samples[:n_fft]
        frames = padded[np.newaxis, :]
    else:
        frame_count = 1 + (len(samples) - n_fft) // hop
        frames = np.lib.stride_tricks.sliding_window_view(samples, n_fft)[::hop][:frame_count]

    rms = np.sqrt(np.sum(frames * frames, axis=1) / n_fft)
    magnitude = np.abs(np.fft.rfft(frames * window[np.newaxis, :], axis=1))
    bin_freqs = np.arange(bin_count, dtype=np.float64) * sr / n_fft

    flux = np.zeros(magnitude.shape[0], dtype=np.float64)
    flux[0] = np.sum(magnitude[0, 1:])
    if magnitude.shape[0] > 1:
        diffs = magnitude[1:, 1:] - magnitude[:-1, 1:]
        flux[1:] = np.sum(np.maximum(diffs, 0.0), axis=1)

    non_dc_mag = magnitude[:, 1:]
    non_dc_freqs = bin_freqs[1:]
    total_mag = np.sum(non_dc_mag, axis=1)
    weighted = non_dc_mag @ non_dc_freqs
    valid = total_mag > 1e-12
    centroid = np.zeros_like(total_mag)
    centroid[valid] = weighted[valid] / total_mag[valid]
    centroid_weighted_sum = float(np.sum(centroid[valid] * total_mag[valid]))
    centroid_weight_total = float(np.sum(total_mag[valid]))

    power = non_dc_mag * non_dc_mag
    flat_mask = (non_dc_freqs >= 100.0) & (non_dc_freqs <= 6000.0)
    power_count = int(np.count_nonzero(flat_mask))
    flat_power = power[:, flat_mask]
    power_sum = np.sum(flat_power, axis=1)
    if power_count:
        log_sum = np.sum(np.log(flat_power + 1e-12), axis=1)
        flatness_values = np.zeros_like(power_sum)
        flat_valid = power_sum > 1e-12
        geo = np.exp(log_sum[flat_valid] / power_count)
        flatness_values[flat_valid] = geo / (power_sum[flat_valid] / power_count)
        flatness_values = np.clip(flatness_values, 0.0, 1.0)
    else:
        flatness_values = np.zeros_like(power_sum)

    low_energy = np.sum(power[:, non_dc_freqs < 200.0], axis=1)
    mid_energy = np.sum(
        power[:, (non_dc_freqs >= 300.0) & (non_dc_freqs <= 3400.0)], axis=1
    )
    high_energy = np.sum(power[:, non_dc_freqs > 4000.0], axis=1)

    chroma_indices: list[int] = []
    chroma_pitch: list[int] = []
    for k in range(bin_count):
        freq = float(bin_freqs[k])
        if MIN_CHROMA_HZ <= freq <= MAX_CHROMA_HZ:
            midi = 69.0 + 12.0 * math.log2(freq / 440.0)
            chroma_indices.append(k)
            chroma_pitch.append(int(round(midi)) % 12)
    if chroma_indices:
        idx = np.asarray(chroma_indices, dtype=np.intp)
        pitch = np.asarray(chroma_pitch, dtype=np.intp)
        bin_power = np.sum(magnitude[:, idx] * magnitude[:, idx], axis=0)
        chroma_acc = np.bincount(pitch, weights=bin_power, minlength=12)
    else:
        chroma_acc = np.zeros(12, dtype=np.float64)

    total_low = float(np.sum(low_energy))
    total_mid = float(np.sum(mid_energy))
    total_high = float(np.sum(high_energy))
    total_band = total_low + total_mid + total_high
    vocal_band_ratio = total_mid / total_band if total_band > 1e-12 else 0.0

    chroma_sum = float(np.sum(chroma_acc))
    if chroma_sum > 1e-12:
        chroma = tuple(float(v) / chroma_sum for v in chroma_acc)
    else:
        chroma = tuple(0.0 for _ in range(12))

    if centroid_weight_total > 1e-12:
        centroid_mean = centroid_weighted_sum / centroid_weight_total
    else:
        centroid_mean = float(np.mean(centroid)) if len(centroid) else 0.0
    brightness = clamp(centroid_mean / 5000.0)

    flux_list = flux.tolist()
    rms_list = rms.tolist()
    flux_mean = float(np.mean(flux)) if len(flux) else 0.0
    rms_mean = float(np.mean(rms)) if len(rms) else 0.0
    flux_peak = percentile(flux_list, 0.9)
    flux_median = percentile(flux_list, 0.5)
    contrast = 0.0
    if flux_peak > 1e-9:
        contrast = clamp((flux_peak - flux_median) / flux_peak)
    transient_ratio = flux_mean / (rms_mean + 1e-6)
    percussiveness = clamp(0.55 * contrast + 0.45 * clamp(transient_ratio * 3.0))
    flatness_list = flatness_values.tolist()

    return AudioFeatures(
        sample_rate=sr,
        duration_sec=audio.duration_sec,
        hop_sec=hop / sr,
        rms_curve=tuple(rms_list),
        onset_env=tuple(flux_list),
        centroid_hz=tuple(centroid.tolist()),
        flatness=tuple(flatness_list),
        low_energy=tuple(low_energy.tolist()),
        mid_energy=tuple(mid_energy.tolist()),
        high_energy=tuple(high_energy.tolist()),
        chroma=chroma,
        vocal_band_ratio=vocal_band_ratio,
        spectral_centroid=centroid_mean,
        brightness=brightness,
        percussiveness=percussiveness,
        flatness_mean=mean(flatness_list),
        energy_mean=rms_mean,
        energy_peak=max(rms_list) if rms_list else 0.0,
    )


def _extract_features_python(audio: AudioData) -> AudioFeatures:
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


def extract_features(audio: AudioData) -> AudioFeatures:
    """Extract frame-level features, using numpy when available.

    numpy is optional (not in base requirements); without it the pure-Python
    implementation is used. Both paths follow the same formulas.
    """
    try:
        return _extract_features_numpy(audio)
    except ImportError:
        return _extract_features_python(audio)
