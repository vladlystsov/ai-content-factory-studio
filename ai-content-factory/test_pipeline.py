from __future__ import annotations

import argparse
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from types import SimpleNamespace


def generate_test_wav(path: Path, duration_sec: float = 20.0, sr: int = 22050) -> Path:
    """Generate a simple synthetic WAV with a tone + rhythmic clicks (no numpy required)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n_samples = int(duration_sec * sr)
    freq = 220.0
    bpm = 120.0
    beat_interval = 60.0 / bpm

    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        for i in range(n_samples):
            t = i / sr
            # base tone (minor-ish feel by adding a slightly detuned fifth)
            sample = 0.18 * math.sin(2 * math.pi * freq * t)
            sample += 0.08 * math.sin(2 * math.pi * freq * 1.5 * t)
            # simple "kick" click on beats
            beat_pos = (t % beat_interval) / beat_interval
            if beat_pos < 0.02:
                sample += 0.6 * (1.0 - beat_pos / 0.02)
            # make the middle louder (so energy picker chooses middle, not start)
            if 4.0 < t < 18.0:
                sample *= 1.4
            else:
                sample *= 0.6
            # clamp
            sample = max(-1.0, min(1.0, sample))
            wf.writeframes(struct.pack("<h", int(sample * 32767)))
    return path


def generate_test_videos(pool_dir: Path, count: int = 2, duration: float = 6.0, size: str = "1280x720") -> list[Path]:
    """Generate small colored mp4 clips using ffmpeg (required for full pipeline)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found in PATH; cannot generate test videos")

    pool_dir.mkdir(parents=True, exist_ok=True)
    colors = ["#1e3a8a", "#7c2d12", "#14532d", "#581c87"]
    out: list[Path] = []
    for i in range(count):
        color = colors[i % len(colors)]
        out_path = pool_dir / f"pool_{i+1}.mp4"
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s={size}:d={duration}:r=30",
            "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed to create test video: {proc.stderr}")
        out.append(out_path)
    return out


def run_generate_only(base_dir: Path) -> None:
    """Generate synthetic input media only."""
    from config import FOLDER_BEATS, FOLDER_VIDEO_POOL

    pool = base_dir / FOLDER_VIDEO_POOL
    beats = base_dir / FOLDER_BEATS
    wav = generate_test_wav(beats / "test_beat.wav")
    print(f"Generated audio: {wav}")
    try:
        vids = generate_test_videos(pool, count=2)
        for v in vids:
            print(f"Generated video: {v}")
    except Exception as e:
        print(f"Skipped video generation (ffmpeg missing?): {e}")
    print(f"Done. Base dir: {base_dir}")


def run_smoke_mock(base_dir: Path) -> None:
    """
    End-to-end smoke test without heavy deps/ffmpeg/whisper/LLM.
    Mocks analysis, LLM, and ffmpeg rendering to verify orchestration + file outputs.
    """
    # Ensure local imports work
    sys.path.insert(0, str(Path(__file__).resolve().parent))

    from config import Settings, TrackCategory
    from db import Database, default_db_path
    import main as main_mod
    import types

    # Prepare env/settings
    os.environ["BASE_SYNC_DIR"] = str(base_dir)
    os.environ["TELEGRAM_BOT_TOKEN"] = ""
    os.environ["TELEGRAM_CHAT_ID"] = ""
    s = Settings(BASE_SYNC_DIR=str(base_dir))
    main_mod.settings = s

    s.ensure_directories()
    db = Database(default_db_path(s.base_sync_dir))

    # Create fake input audio file
    audio_path = s.beats_dir / "test_beat.wav"
    generate_test_wav(audio_path, duration_sec=20.0)
    (s.video_pool_dir / "dummy1.mp4").write_bytes(b"fake")
    (s.video_pool_dir / "dummy2.mp4").write_bytes(b"fake")

    # Mock analysis (inject fake module to avoid heavy deps like numpy/librosa)
    def fake_analyze_audio(path, category, **kwargs):
        return SimpleNamespace(
            source_path=path,
            category=category,
            duration_seconds=20.0,
            sample_rate=22050,
            fragment_start=4.0,
            fragment_end=20.0,
            fragment_duration=16.0,
            bpm=120.0,
            beat_times=[i * 0.5 for i in range(32)],
            cut_timestamps=[0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0],
            key_note="A",
            key_mode="minor",
            energy_score=0.2,
            transcript_text="",
            transcript_segments=[],
        )

    fake_audio_mod = types.ModuleType("audio_analyzer")
    fake_audio_mod.analyze_audio = fake_analyze_audio  # type: ignore[attr-defined]
    # also provide dataclass names in case other modules import them
    fake_audio_mod.TranscriptSegment = SimpleNamespace  # type: ignore[attr-defined]
    fake_audio_mod.WordTimestamp = SimpleNamespace  # type: ignore[attr-defined]
    fake_audio_mod.AnalysisResult = SimpleNamespace  # type: ignore[attr-defined]
    sys.modules["audio_analyzer"] = fake_audio_mod

    import ai_promoter
    import video_editor
    import notifier


    # Mock LLM
    def fake_generate_promo_plan(**kwargs):
        return SimpleNamespace(
            video_hook="Кто бы залетел на этот бит?",
            post_caption="Новый бит уже здесь. Кто на фит? Пишите в комментарии.\n\n#beat #typebeat #producer #music #reels #shorts #newmusic",
            filming_idea="Сними 10 секунд в студии: руки на MIDI-клавиатуре, крупный план, легкое движение камеры.",
            promo_strategy=[
                "Выложи сниппет с этим хуком и спроси, кто бы записался на фит.",
                "Сделай вторую версию с другим первым кадром и сравни удержание.",
                "Отправь бит 5 артистам в личку с коротким CTA на комментарий под Reels.",
            ],
            raw_response={"mock": True},
        )

    ai_promoter.generate_promo_plan = fake_generate_promo_plan  # type: ignore

    # Mock renderer (creates dummy mp4 files)
    def fake_render_variants(*, output_dir, variants=2, **kwargs):
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        results = []
        for i in range(1, variants + 1):
            p = output_dir / f"variant_{i}.mp4"
            p.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"fakevideo")
            results.append(SimpleNamespace(variant_index=i, output_path=p, footage_plan=[]))
        return results

    video_editor.render_variants = fake_render_variants  # type: ignore

    # Mock notifier
    class FakeNotifier:
        def __init__(self, settings):
            self.enabled = False
        def send_promo_package(self, **kwargs):
            print("Telegram send skipped (mock)")

    notifier.TelegramNotifier = FakeNotifier  # type: ignore

    # Run
    main_mod.process_file(audio_path, TrackCategory.BEATS, db)

    # Verify outputs
    outputs = list(s.output_dir.glob("test_beat_*"))
    if not outputs:
        raise SystemExit("SMOKE FAIL: no output folder created")
    out = outputs[0]
    expected = ["variant_1.mp4", "variant_2.mp4", "promo_plan.md", "subtitles.ass"]
    missing = [name for name in expected if not (out / name).exists()]
    if missing:
        raise SystemExit(f"SMOKE FAIL: missing files: {missing}")

    plan_text = (out / "promo_plan.md").read_text(encoding="utf-8")
    for needle in ["Кто бы залетел на этот бит?", "Стратегия продвижения", "test_beat.wav"]:
        if needle not in plan_text:
            raise SystemExit(f"SMOKE FAIL: promo_plan.md missing '{needle}'")

    # DB should be marked done
    file_hash = Database.compute_file_hash(audio_path)
    if not db.is_processed(file_hash, TrackCategory.BEATS):
        raise SystemExit("SMOKE FAIL: db not marked done")

    print("SMOKE OK")
    print(f"Output: {out}")
    for p in sorted(out.iterdir()):
        print(f" - {p.name} ({p.stat().st_size} bytes)")


def run_full(base_dir: Path) -> None:
    """
    Full local run (requires ffmpeg + python deps + configured LLM provider).
    Generates test media then processes one file through the real pipeline.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))

    from config import Settings, TrackCategory
    from db import Database, default_db_path
    import main as main_mod

    os.environ.setdefault("BASE_SYNC_DIR", str(base_dir))
    s = Settings(BASE_SYNC_DIR=str(base_dir))
    main_mod.settings = s
    s.ensure_directories()

    # Generate media
    audio_path = s.beats_dir / "test_beat.wav"
    generate_test_wav(audio_path, duration_sec=20.0)
    print(f"Generated: {audio_path}")
    vids = generate_test_videos(s.video_pool_dir, count=2, duration=8.0)
    for v in vids:
        print(f"Generated: {v}")

    db = Database(default_db_path(s.base_sync_dir))
    main_mod.process_file(audio_path, TrackCategory.BEATS, db)

    outputs = list(s.output_dir.glob("test_beat_*"))
    if not outputs:
        raise SystemExit("FULL RUN FAIL: no output folder created")
    out = outputs[0]
    print("FULL RUN OK")
    print(f"Output: {out}")
    for p in sorted(out.iterdir()):
        print(f" - {p.name} ({p.stat().st_size} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Test/smoke runner for AI Content Factory")
    parser.add_argument("--mode", choices=["smoke", "generate-only", "full"], default="smoke")
    parser.add_argument("--base-dir", default=None, help="Base sync dir to use (default: temp dir)")
    args = parser.parse_args()

    if args.base_dir:
        base_dir = Path(args.base_dir).resolve()
        base_dir.mkdir(parents=True, exist_ok=True)
        cleanup = False
    else:
        base_dir = Path(tempfile.mkdtemp(prefix="acf_test_"))
        cleanup = args.mode == "smoke"

    print(f"Base dir: {base_dir}")
    try:
        if args.mode == "generate-only":
            run_generate_only(base_dir)
        elif args.mode == "smoke":
            run_smoke_mock(base_dir)
        else:
            run_full(base_dir)
    finally:
        if cleanup:
            shutil.rmtree(base_dir, ignore_errors=True)
            print("(cleaned up temp dir)")


if __name__ == "__main__":
    main()
