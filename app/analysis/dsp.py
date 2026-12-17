from __future__ import annotations

import math
from functools import lru_cache


def next_power_of_two(value: int) -> int:
    n = 1
    while n < value:
        n <<= 1
    return n


@lru_cache(maxsize=8)
def hann_window(size: int) -> tuple[float, ...]:
    if size <= 1:
        return (1.0,)
    denominator = size - 1
    return tuple(0.5 - 0.5 * math.cos(2.0 * math.pi * n / denominator) for n in range(size))


def fft(values: list[complex]) -> list[complex]:
    """Iterative radix-2 Cooley-Tukey FFT. Length must be a power of two."""
    n = len(values)
    if n == 0 or n & (n - 1):
        raise ValueError("FFT length must be a power of two")
    data = list(values)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            data[i], data[j] = data[j], data[i]

    length = 2
    while length <= n:
        angle = -2.0 * math.pi / length
        w_step = complex(math.cos(angle), math.sin(angle))
        half = length >> 1
        for start in range(0, n, length):
            w = 1.0 + 0.0j
            for k in range(start, start + half):
                u = data[k]
                v = data[k + half] * w
                data[k] = u + v
                data[k + half] = u - v
                w *= w_step
        length <<= 1
    return data


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def normalize(values: list[float]) -> list[float]:
    peak = max(values) if values else 0.0
    if peak <= 1e-12:
        return [0.0] * len(values)
    return [v / peak for v in values]


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[idx]
