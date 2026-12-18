"""Heuristic footage analysis used by the M4 skeleton.

Real shot/motion/face extraction will evolve into the dedicated M4/M5 worker;
keeping a deterministic fallback here lets the planner and storyboard work
without optional ML dependencies or FFmpeg installed.
"""

from __future__ import annotations

from app.contracts.footage import FootageAnalysis

COLOR_PALETTE = ("warm", "cool", "neutral", "monochrome", "vivid")
TAG_WORDS = (
    "city",
    "studio",
    "live",
    "dance",
    "nature",
    "portrait",
    "street",
    "night",
    "sunset",
    "beach",
    "forest",
    "crowd",
)


def analyze_video(
    *,
    name: str,
    sha256: str,
    width: int | None = None,
    height: int | None = None,
    fps: float | None = None,
    duration_sec: float | None = None,
) -> FootageAnalysis:
    seed = int(sha256[:16], 16) if sha256 else 0
    motion = round(0.25 + ((seed >> 4) % 60) / 100.0, 3)
    brightness = round(0.3 + ((seed >> 12) % 60) / 100.0, 3)
    color = COLOR_PALETTE[(seed >> 20) % len(COLOR_PALETTE)]
    faces = (seed >> 28) % 3
    stability = round(0.7 + ((seed >> 32) % 30) / 100.0, 3)

    tags: list[str] = []
    lower_name = name.lower()
    for word in TAG_WORDS:
        if word in lower_name:
            tags.append(word)
    if width and height:
        if height > width:
            tags.append("vertical")
        elif width > height:
            tags.append("horizontal")
        if min(width, height) >= 1080:
            tags.append("full-hd")
    if fps and fps >= 50:
        tags.append("high-fps")
    if duration_sec and duration_sec <= 5:
        tags.append("short")
    if not tags:
        tags.append("footage")

    return FootageAnalysis(
        motion=motion,
        brightness=brightness,
        color=color,
        faces=faces,
        stability=stability,
        tags=tags[:6],
    )
