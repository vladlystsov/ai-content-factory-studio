from __future__ import annotations

import logging
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from config import TrackCategory, settings, setup_logging
from db import Database, default_db_path
from watcher import FileWatcher

logger = logging.getLogger(__name__)


def _safe_name(name: str) -> str:
    keep = []
    for ch in name:
        if ch.isalnum() or ch in ("-", "_", "."):
            keep.append(ch)
        elif ch in (" ", "(", ")", "[", "]"):
            keep.append("_")
        # skip other chars
    out = "".join(keep).strip("._")
    return out[:80] or "track"


def _make_output_dir(base_output: Path, track_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    track_name = _safe_name(track_path.stem)
    out = base_output / f"{track_name}_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _write_promo_plan_md(
    *,
    out_dir: Path,
    track_path: Path,
    category: TrackCategory,
    analysis: object,
    plan: object,
) -> Path:
    # Local imports avoided; we accept duck-typed objects to keep this flexible.
    md_path = out_dir / "promo_plan.md"
    bpm = getattr(analysis, "bpm", 0.0)
    key_note = getattr(analysis, "key_note", "unknown")
    key_mode = getattr(analysis, "key_mode", "unknown")
    fragment_start = getattr(analysis, "fragment_start", 0.0)
    fragment_end = getattr(analysis, "fragment_end", 0.0)
    transcript_text = getattr(analysis, "transcript_text", "") or "(нет текста / инструментал)"

    hook = getattr(plan, "video_hook", "")
    caption = getattr(plan, "post_caption", "")
    filming = getattr(plan, "filming_idea", "")
    strategy = getattr(plan, "promo_strategy", []) or []

    strategy_lines = "\n".join(f"{i+1}. {step}" for i, step in enumerate(strategy))

    content = f"""# Promo Plan — {track_path.name}

## Трек
- **Файл:** {track_path.name}
- **Категория:** {category.value}
- **BPM:** {bpm:.1f}
- **Тональность/характер:** {key_note} {key_mode}
- **Выбранный фрагмент:** {fragment_start:.2f}s — {fragment_end:.2f}s

## Хук для первых 3 секунд видео
{hook}

## Готовый текст поста (Reels / Shorts / TikTok)
{caption}

## Идея для досъемки (10 сек)
{filming}

## Стратегия продвижения
{strategy_lines}

## Распознанный текст фрагмента
{transcript_text}
"""
    md_path.write_text(content, encoding="utf-8")
    return md_path


def process_file(path: Path, category: TrackCategory, db: Database) -> None:
    """
    Full processing pipeline for a single audio file.
    """
    from ai_promoter import generate_promo_plan
    from audio_analyzer import analyze_audio
    from notifier import TelegramNotifier
    from subtitle_gen import generate_ass_subtitles
    from video_editor import render_variants

    logger.info("Processing file: %s [%s]", path, category.value)

    try:
        file_hash = Database.compute_file_hash(path)
    except Exception:
        logger.exception("Failed to hash file: %s", path)
        return

    if db.is_processed(file_hash, category):
        logger.info("Skipping already processed file (hash match): %s", path.name)
        return

    db.mark_processing(file_path=path, file_hash=file_hash, category=category)

    try:
        # 1) Audio analysis
        analysis = analyze_audio(
            path,
            category,
            target_seconds=settings.clip_target_seconds,
            min_seconds=settings.clip_min_seconds,
            max_seconds=settings.clip_max_seconds,
            whisper_model=settings.whisper_model,
            whisper_device=settings.whisper_device,
            whisper_compute_type=settings.whisper_compute_type,
        )

        # 2) AI promo plan
        plan = generate_promo_plan(
            settings=settings,
            category=category,
            track_name=path.name,
            bpm=analysis.bpm,
            key_note=analysis.key_note,
            key_mode=analysis.key_mode,
            transcript_text=analysis.transcript_text,
        )

        # 3) Output folder
        out_dir = _make_output_dir(settings.output_dir, path)

        # 4) Subtitles
        ass_path = out_dir / "subtitles.ass"
        generate_ass_subtitles(
            output_path=ass_path,
            hook_text=plan.video_hook,
            segments=analysis.transcript_segments,
            video_width=1080,
            video_height=1920,
            hook_duration=3.5,
        )

        # 5) Render variants
        results = render_variants(
            audio_path=path,
            fragment_start=analysis.fragment_start,
            fragment_duration=analysis.fragment_duration,
            cut_timestamps=analysis.cut_timestamps,
            ass_path=ass_path,
            output_dir=out_dir,
            video_pool_dir=settings.video_pool_dir,
            variants=settings.variants_per_track,
            fps=settings.output_fps,
            encoder_preference=settings.video_encoder,
        )

        # 6) Promo plan markdown
        promo_md = _write_promo_plan_md(
            out_dir=out_dir,
            track_path=path,
            category=category,
            analysis=analysis,
            plan=plan,
        )

        db.mark_done(file_hash, category, str(out_dir))
        logger.info("Done: %s -> %s", path.name, out_dir)

        # 7) Telegram notification
        notifier = TelegramNotifier(settings)
        video_paths = [r.output_path for r in results]
        notifier.send_promo_package(
            video_paths=video_paths,
            promo_plan_path=promo_md,
            caption=f"Готово: {path.name} ({category.value}, {analysis.bpm:.0f} BPM)",
        )

    except Exception as e:
        logger.exception("Failed to process %s", path)
        try:
            db.mark_failed(file_hash, category, str(e))
        except Exception:
            logger.exception("Also failed to mark DB as failed")


def main() -> int:
    setup_logging(settings.log_level)
    logger.info("AI Content Factory starting up")
    logger.info("Base sync dir: %s", settings.base_sync_dir)

    settings.ensure_directories()
    logger.info("Ensured folder structure under %s", settings.base_sync_dir)

    db = Database(default_db_path(settings.base_sync_dir))
    logger.info("Database initialized at %s", db.db_path)

    def on_ready(path: Path, category: TrackCategory) -> None:
        process_file(path, category, db)

    watcher = FileWatcher(settings, on_file_ready=on_ready, stability_seconds=3.0)
    watcher.scan_existing()
    watcher.start()

    logger.info("Watcher is running. Press Ctrl+C to stop.")

    stop = {"flag": False}

    def _handle_signal(signum: int, frame: object) -> None:  # noqa: ARG001
        logger.info("Received signal %s, shutting down...", signum)
        stop["flag"] = True

    signal.signal(signal.SIGINT, _handle_signal)
    try:
        signal.signal(signal.SIGTERM, _handle_signal)
    except Exception:
        pass

    try:
        while not stop["flag"]:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt, shutting down...")
    finally:
        watcher.stop()
        logger.info("Stopped.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
