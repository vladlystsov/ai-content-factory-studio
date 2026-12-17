from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.contracts import (  # noqa: E402
    AssetKind,
    AssetRef,
    AssetRole,
    AssetStatus,
    ProjectManifest,
    ProjectSettings,
    TrackSummary,
)

SAMPLE_RATE = 44_100
BPM = 120.0
BEAT_STEP = 60.0 / BPM
OFFSET_SEC = 0.13
DURATION_SEC = 12.0


def _find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        winget_root = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            for candidate in winget_root.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"):
                return str(candidate)
    return None


def write_click_track(path: Path) -> None:
    """Write a 120 BPM click track whose first beat starts at OFFSET_SEC."""
    total_samples = int(DURATION_SEC * SAMPLE_RATE)
    samples = [0.0] * total_samples
    beat = 0
    while True:
        start = OFFSET_SEC + beat * BEAT_STEP
        if start >= DURATION_SEC:
            break
        start_idx = int(start * SAMPLE_RATE)
        length = int(0.06 * SAMPLE_RATE)
        freq = 1500.0 if beat % 4 == 0 else 1000.0
        amp = 0.9 if beat % 4 == 0 else 0.6
        for n in range(length):
            idx = start_idx + n
            if idx >= total_samples:
                break
            envelope = math.exp(-n / (0.012 * SAMPLE_RATE))
            samples[idx] = amp * envelope * math.sin(2 * math.pi * freq * n / SAMPLE_RATE)
        beat += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in samples)
        wf.writeframes(frames)


def write_sample_lrc(path: Path) -> None:
    content = (
        "[ti:Click Track]\n"
        "[ar:ACF Studio]\n"
        "[offset:0]\n"
        "[00:00.63]первая строка\n"
        "[00:02.63]вторая строка\n"
        "[00:04.63]третья строка\n"
        "[00:06.63]четвёртая строка\n"
    )
    path.write_text(content, encoding="utf-8")


def generate_clips(out_dir: Path, ffmpeg: str | None) -> list[Path]:
    if not ffmpeg:
        return []
    clips: list[Path] = []
    colors = ["0x1f3a5f", "0x5f1f3a", "0x1f5f3a"]
    clip_dir = out_dir / "clips"
    clip_dir.mkdir(parents=True, exist_ok=True)
    for idx, color in enumerate(colors, start=1):
        target = clip_dir / f"clip_{idx:02d}.mp4"
        if target.exists():
            clips.append(target)
            continue
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=540x960:d=4:r=30",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-movflags",
            "+faststart",
            str(target),
        ]
        completed = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if completed.returncode == 0 and target.exists():
            clips.append(target)
    return clips


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_project(out_dir: Path, audio: Path, clips: list[Path]) -> ProjectManifest:
    assets = [
        AssetRef(
            id="a1",
            kind=AssetKind.AUDIO,
            role=AssetRole.SOURCE,
            path="audio/clicks.wav",
            sha256=sha256_file(audio),
            size_bytes=audio.stat().st_size,
            mime="audio/wav",
            duration_sec=DURATION_SEC,
            status=AssetStatus.READY,
        )
    ]
    for idx, clip in enumerate(clips, start=1):
        assets.append(
            AssetRef(
                id=f"v{idx}",
                kind=AssetKind.VIDEO,
                role=AssetRole.POOL,
                path=f"video_pool/{clip.name}",
                sha256=sha256_file(clip),
                size_bytes=clip.stat().st_size,
                mime="video/mp4",
                duration_sec=4.0,
                width=540,
                height=960,
                fps=30.0,
                status=AssetStatus.READY,
            )
        )
    return ProjectManifest(
        project_id="fixture-project",
        name="Fixture: Click Track Promo",
        slug="fixture-click-track-promo",
        revision=1,
        device_id="fixture-generator",
        updated_at="2026-12-17T00:00:00Z",
        settings=ProjectSettings(fps=30, resolution=(1080, 1920)),
        track=TrackSummary(
            asset_id="a1",
            title="Click Track",
            artist="ACF Studio",
            category="beats",
            bpm=BPM,
            key="A minor",
            genre="electronic",
            mood="neutral",
            language="ru",
            duration_sec=DURATION_SEC,
        ),
        assets=assets,
        lyrics={"document_id": "l1", "path": "lyrics/lyrics.json", "lrc_path": "tests/fixtures/sample.lrc"},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deterministic M0 test fixtures")
    parser.add_argument("--out", type=Path, default=ROOT / "tests" / "fixtures")
    args = parser.parse_args()

    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    audio = out_dir / "clicks.wav"
    write_click_track(audio)

    lrc = out_dir / "sample.lrc"
    write_sample_lrc(lrc)

    ffmpeg = _find_ffmpeg()
    clips = generate_clips(out_dir, ffmpeg)

    project = build_project(out_dir, audio, clips)
    (out_dir / "project.sample.json").write_text(
        project.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )

    beats = []
    beat = 0
    while OFFSET_SEC + beat * BEAT_STEP < DURATION_SEC - 1e-9:
        beats.append(round(OFFSET_SEC + beat * BEAT_STEP, 6))
        beat += 1

    meta = {
        "bpm": BPM,
        "beat_offset_sec": OFFSET_SEC,
        "duration_sec": DURATION_SEC,
        "beats": beats,
        "audio": "clicks.wav",
        "lrc": "sample.lrc",
        "clips": [f"clips/{clip.name}" for clip in clips],
        "ffmpeg_found": bool(ffmpeg),
    }
    (out_dir / "fixtures.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    print(f"fixtures written to {out_dir}")
    print(f"  audio: {audio.name}, beats: {len(beats)}, lrc: {lrc.name}")
    print(f"  clips: {len(clips)} (ffmpeg={'yes' if ffmpeg else 'no'})")
    print("  project: project.sample.json")


if __name__ == "__main__":
    main()
