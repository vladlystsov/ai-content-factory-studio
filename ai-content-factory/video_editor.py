from __future__ import annotations

import json
import logging
import math
import random
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from config import VIDEO_EXTENSIONS

logger = logging.getLogger(__name__)


class FFmpegError(RuntimeError):
    pass


@dataclass
class FootageClip:
    source: Path
    start: float
    duration: float


@dataclass
class RenderResult:
    variant_index: int
    output_path: Path
    footage_plan: list[FootageClip]


def render_variants(
    *,
    audio_path: Path,
    fragment_start: float,
    fragment_duration: float,
    cut_timestamps: list[float],
    ass_path: Path,
    output_dir: Path,
    video_pool_dir: Path,
    variants: int = 2,
    fps: int = 30,
    encoder_preference: str = "auto",
    seed: Optional[int] = None,
) -> list[RenderResult]:
    """Render N vertical promo variants for one audio fragment."""
    output_dir.mkdir(parents=True, exist_ok=True)
    pool = list_video_pool(video_pool_dir)
    if not pool:
        raise FFmpegError(
            f"No video files found in pool: {video_pool_dir}. "
            f"Add .mp4/.mov files to {video_pool_dir}."
        )

    segment_durations = _segment_durations_from_cuts(cut_timestamps, fragment_duration)
    if not segment_durations:
        raise FFmpegError("No valid segment durations derived from cut_timestamps")

    encoder = resolve_encoder(encoder_preference)
    logger.info("Using video encoder: %s", encoder)

    rng = random.Random(seed)
    results: list[RenderResult] = []
    for i in range(1, variants + 1):
        out_path = output_dir / f"variant_{i}.mp4"
        plan = pick_footage_plan(pool, segment_durations, rng=rng)
        logger.info("Rendering variant %d with %d segments", i, len(plan))
        _render_single_variant(
            output_path=out_path,
            footage_plan=plan,
            segment_durations=segment_durations,
            audio_path=audio_path,
            fragment_start=fragment_start,
            fragment_duration=fragment_duration,
            ass_path=ass_path,
            fps=fps,
            encoder=encoder,
        )
        results.append(RenderResult(variant_index=i, output_path=out_path, footage_plan=plan))
    return results


def list_video_pool(video_pool_dir: Path) -> list[Path]:
    if not video_pool_dir.exists():
        return []
    files: list[Path] = []
    for p in video_pool_dir.iterdir():
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS and not p.name.startswith("."):
            files.append(p)
    return sorted(files)


def resolve_encoder(preference: str = "auto") -> str:
    pref = (preference or "auto").lower()
    if pref == "libx264":
        return "libx264"
    if pref == "h264_nvenc":
        if _encoder_available("h264_nvenc"):
            return "h264_nvenc"
        logger.warning("h264_nvenc requested but not available, falling back to libx264")
        return "libx264"
    # auto
    if _encoder_available("h264_nvenc"):
        return "h264_nvenc"
    return "libx264"


def _encoder_available(name: str) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    try:
        # Check encoder list
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return False
        return name in proc.stdout
    except Exception:
        return False


def ffprobe_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise FFmpegError("ffprobe not found in PATH. Please install FFmpeg.")
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe failed for {path}: {proc.stderr.strip()}")
    try:
        return float(proc.stdout.strip())
    except ValueError as e:
        raise FFmpegError(f"Could not parse duration for {path}: {proc.stdout!r}") from e


def pick_footage_plan(
    pool: list[Path],
    segment_durations: list[float],
    *,
    rng: random.Random,
) -> list[FootageClip]:
    """
    Pick a source clip for each segment. Allows reusing same source file with different
    random offsets when pool is small.
    """
    durations_cache: dict[Path, float] = {}

    def get_dur(p: Path) -> float:
        if p not in durations_cache:
            try:
                durations_cache[p] = ffprobe_duration(p)
            except Exception:
                logger.exception("Failed to probe duration for %s; assuming 0", p)
                durations_cache[p] = 0.0
        return durations_cache[p]

    plan: list[FootageClip] = []
    # Shuffle pool order per variant for variety, but keep deterministic under rng.
    shuffled = pool[:]
    rng.shuffle(shuffled)

    for idx, seg_dur in enumerate(segment_durations):
        # Try to find a source that can fit this segment
        chosen: Optional[FootageClip] = None
        candidates = shuffled[idx % len(shuffled) :] + shuffled[: idx % len(shuffled)]
        # Add some random extra picks to vary offsets
        rng.shuffle(candidates)

        for src in candidates:
            src_dur = get_dur(src)
            if src_dur <= 0.5:
                continue
            if src_dur >= seg_dur + 0.1:
                max_start = max(0.0, src_dur - seg_dur - 0.1)
                start = rng.uniform(0.0, max_start) if max_start > 0 else 0.0
                chosen = FootageClip(source=src, start=round(start, 3), duration=round(seg_dur, 3))
                break

        if chosen is None:
            # Fallback: use the longest available source and loop/trim via start=0
            longest = max(pool, key=get_dur)
            src_dur = get_dur(longest)
            if src_dur <= 0.5:
                raise FFmpegError("No usable videos in pool (all too short or unreadable)")
            start = 0.0
            if src_dur > seg_dur + 0.1:
                start = rng.uniform(0.0, max(0.0, src_dur - seg_dur - 0.1))
            chosen = FootageClip(source=longest, start=round(start, 3), duration=round(min(seg_dur, src_dur), 3))

        plan.append(chosen)

    return plan


def _segment_durations_from_cuts(cut_timestamps: list[float], fragment_duration: float) -> list[float]:
    if not cut_timestamps:
        return [fragment_duration]
    cuts = sorted(set(float(x) for x in cut_timestamps))
    if cuts[0] > 0.0:
        cuts.insert(0, 0.0)
    if cuts[-1] < fragment_duration:
        cuts.append(float(fragment_duration))
    durations: list[float] = []
    for a, b in zip(cuts, cuts[1:]):
        d = b - a
        if d > 0.05:
            durations.append(round(d, 4))
    return durations


def _render_single_variant(
    *,
    output_path: Path,
    footage_plan: list[FootageClip],
    segment_durations: list[float],
    audio_path: Path,
    fragment_start: float,
    fragment_duration: float,
    ass_path: Path,
    fps: int,
    encoder: str,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FFmpegError("ffmpeg not found in PATH. Please install FFmpeg.")

    with tempfile.TemporaryDirectory(prefix="acf_render_") as tmpdir:
        tmp = Path(tmpdir)
        segment_files: list[Path] = []
        for i, (clip, seg_dur) in enumerate(zip(footage_plan, segment_durations), start=1):
            seg_path = tmp / f"seg_{i:03d}.mp4"
            _render_segment(
                ffmpeg=ffmpeg,
                src=clip.source,
                src_start=clip.start,
                seg_duration=seg_dur,
                out_path=seg_path,
                fps=fps,
                encoder=encoder,
                segment_index=i,
            )
            segment_files.append(seg_path)

        concat_list = tmp / "concat.txt"
        _write_concat_list(concat_list, segment_files)

        video_concat = tmp / "video_concat.mp4"
        _concat_segments(ffmpeg, concat_list, video_concat)

        # Final mux: attach audio fragment + burn subtitles
        _mux_audio_subs(
            ffmpeg=ffmpeg,
            video_path=video_concat,
            audio_path=audio_path,
            fragment_start=fragment_start,
            fragment_duration=fragment_duration,
            ass_path=ass_path,
            output_path=output_path,
            fps=fps,
            encoder=encoder,
        )


def _render_segment(
    *,
    ffmpeg: str,
    src: Path,
    src_start: float,
    seg_duration: float,
    out_path: Path,
    fps: int,
    encoder: str,
    segment_index: int,
) -> None:
    # Base filters: scale to cover 1080x1920 then crop center.
    # Slight dynamic zoom (3-5%) via zoompan. We vary direction slightly per segment.
    frames = max(1, int(round(seg_duration * fps)))
    # zoom from 1.0 to 1.04 (4%) across the clip
    zoom_start = 1.0
    zoom_end = 1.04 if segment_index % 2 == 1 else 1.03
    # zoompan expects z expression in terms of frame number 'on' or 'in'
    # z increases linearly: zoom_start + (zoom_end-zoom_start) * on/(frames-1)
    denom = max(1, frames - 1)
    z_expr = f"{zoom_start:.5f}+({(zoom_end-zoom_start):.5f})*on/{denom}"
    # Keep centered while zooming
    x_expr = "iw/2-(iw/zoom/2)"
    y_expr = "ih/2-(ih/zoom/2)"

    vf = (
        f"fps={fps},"
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d=1:s=1080x1920:fps={fps},"
        "eq=contrast=1.06:saturation=1.10:brightness=0.01,"
        "format=yuv420p"
    )

    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{src_start:.3f}",
        "-t",
        f"{seg_duration:.3f}",
        "-i",
        str(src),
        "-vf",
        vf,
        "-an",
        "-r",
        str(fps),
        "-c:v",
        encoder,
    ]
    cmd += _encoder_args(encoder, fps)
    cmd += [str(out_path)]

    logger.debug("FFmpeg segment cmd: %s", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        # If nvenc failed mid-way, retry with libx264 once
        if encoder == "h264_nvenc":
            logger.warning("NVENC segment render failed, retrying with libx264: %s", proc.stderr[-400:])
            _render_segment(
                ffmpeg=ffmpeg,
                src=src,
                src_start=src_start,
                seg_duration=seg_duration,
                out_path=out_path,
                fps=fps,
                encoder="libx264",
                segment_index=segment_index,
            )
            return
        raise FFmpegError(f"ffmpeg segment render failed: {proc.stderr[-800:]}")


def _concat_segments(ffmpeg: str, concat_list: Path, output_path: Path) -> None:
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list),
        "-c",
        "copy",
        str(output_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise FFmpegError(f"ffmpeg concat failed: {proc.stderr[-800:]}")


def _mux_audio_subs(
    *,
    ffmpeg: str,
    video_path: Path,
    audio_path: Path,
    fragment_start: float,
    fragment_duration: float,
    ass_path: Path,
    output_path: Path,
    fps: int,
    encoder: str,
) -> None:
    # Burn ASS subtitles. Need to escape path for ffmpeg filter.
    ass_filter_path = _escape_filter_path(ass_path)

    # Audio: trim to fragment, fade in/out
    fade_out_start = max(0.0, fragment_duration - 0.5)
    audio_filter = (
        f"[1:a]atrim=start={fragment_start:.3f}:duration={fragment_duration:.3f},"
        f"asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.2,afade=t=out:st={fade_out_start:.3f}:d=0.5[aout]"
    )
    video_filter = f"[0:v]ass='{ass_filter_path}',format=yuv420p[vout]"

    filter_complex = audio_filter + ";" + video_filter

    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-i",
        str(audio_path),
        "-filter_complex",
        filter_complex,
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        encoder,
    ]
    cmd += _encoder_args(encoder, fps)
    cmd += [
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        "-t",
        f"{fragment_duration:.3f}",
        str(output_path),
    ]

    logger.debug("FFmpeg mux cmd: %s", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        if encoder == "h264_nvenc":
            logger.warning("NVENC mux failed, retrying with libx264: %s", proc.stderr[-400:])
            _mux_audio_subs(
                ffmpeg=ffmpeg,
                video_path=video_path,
                audio_path=audio_path,
                fragment_start=fragment_start,
                fragment_duration=fragment_duration,
                ass_path=ass_path,
                output_path=output_path,
                fps=fps,
                encoder="libx264",
            )
            return
        raise FFmpegError(f"ffmpeg mux/render failed: {proc.stderr[-1000:]}")


def _encoder_args(encoder: str, fps: int) -> list[str]:
    if encoder == "h264_nvenc":
        return [
            "-preset",
            "p4",
            "-tune",
            "hq",
            "-rc",
            "vbr",
            "-cq",
            "23",
            "-b:v",
            "0",
            "-pix_fmt",
            "yuv420p",
        ]
    # libx264
    return [
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
    ]


def _escape_filter_path(path: Path) -> str:
    """
    Escape a file path for use inside ffmpeg filter arguments (e.g. ass='...').
    Works for Windows and POSIX.
    """
    p = path.resolve().as_posix()  # uses forward slashes
    # Escape backslashes first (as_posix already removed them on Windows, but be safe)
    p = p.replace("\\", "/")
    # Escape colon (drive letter like C:/...) -> C\:/
    if len(p) >= 2 and p[1] == ":":
        p = p[0] + "\\:" + p[2:]
    # Escape single quote for ffmpeg filter quoting
    p = p.replace("'", "'\\''")
    # Escape special chars that can break filter parsing
    p = p.replace(",", "\\,")
    return p


def _write_concat_list(list_path: Path, files: list[Path]) -> None:
    lines: list[str] = []
    for f in files:
        # concat demuxer expects: file 'path'
        # Escape single quotes in path
        p = f.resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{p}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
