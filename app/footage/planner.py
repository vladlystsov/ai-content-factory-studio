from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from app.contracts import (
    AudioTrack,
    EditDecisionList,
    Fragment,
    Hook,
    LyricsDocument,
    SubtitleEvent,
    Subtitles,
    VideoSegment,
    VideoTrack,
)
from app.footage.errors import EdlValidationError, FootageValidationError

DEFAULT_STYLE_ID = "hook-dark-01"
SUBTITLE_MAX_OVERLAP_SEC = 0.05


@dataclass(frozen=True)
class ClipInfo:
    asset_id: str
    duration_sec: float
    favorite: bool = False
    excluded: bool = False
    locked: bool = False
    motion: float = 0.5
    brightness: float = 0.5


@dataclass(frozen=True)
class PlanResult:
    edl: EditDecisionList
    seed: int
    variant: int


@dataclass
class PlanOptions:
    track_id: str
    duration_sec: float
    fps: int
    resolution: tuple[int, int]
    audio_asset_id: str
    bpm: float | None
    clips: list[ClipInfo]
    default_style_id: str | None = DEFAULT_STYLE_ID
    hook_text: str | None = None
    lyrics: LyricsDocument | None = None
    existing_edl: EditDecisionList | None = None
    edl_id: str | None = None
    variant: int = 1
    seed: int | None = None
    keep_locked: bool = True
    fragment_start_sec: float = 0.0


def _clip_frames(clip: ClipInfo, fps: int) -> int:
    if clip.duration_sec <= 0:
        return 0
    return max(1, math.floor(clip.duration_sec * fps + 1e-6))


def _desired_block_frames(bpm: float | None, fps: int) -> int:
    if bpm and bpm > 0:
        beats = 4 if bpm <= 160 else 2
        block = round((60.0 / bpm) * beats * fps)
    else:
        block = fps * 2
    return max(1, min(block, fps * 4))


def _locked_segments(
    options: PlanOptions, clips_by_id: dict[str, ClipInfo], total_frames: int
) -> list[VideoSegment]:
    if not options.keep_locked or options.existing_edl is None:
        return []
    kept: list[VideoSegment] = []
    previous_end_frame = 0
    for segment in options.existing_edl.video_tracks[0].segments:
        clip = clips_by_id.get(segment.asset_id)
        if clip is None or not clip.locked:
            continue
        start_frame = round(segment.timeline_start * options.fps)
        end_frame = round(segment.timeline_end * options.fps)
        if start_frame < previous_end_frame or end_frame <= start_frame:
            continue
        if end_frame > total_frames:
            continue
        kept.append(
            VideoSegment(
                asset_id=segment.asset_id,
                in_sec=segment.in_sec,
                out_sec=segment.out_sec,
                timeline_start=start_frame / options.fps,
                timeline_end=end_frame / options.fps,
                speed=segment.speed,
                zoom=segment.zoom,
                transition=segment.transition,
            )
        )
        previous_end_frame = end_frame
    return kept


def _free_intervals(locked: list[VideoSegment], total_frames: int, fps: int) -> list[tuple[int, int]]:
    intervals: list[tuple[int, int]] = []
    cursor = 0
    for segment in locked:
        start_frame = round(segment.timeline_start * fps)
        if start_frame > cursor:
            intervals.append((cursor, start_frame))
        cursor = max(cursor, round(segment.timeline_end * fps))
    if cursor < total_frames:
        intervals.append((cursor, total_frames))
    return intervals


def _shuffle_pool(pool: list[ClipInfo], rng: random.Random, previous_id: str | None) -> list[ClipInfo]:
    deck = list(pool)
    rng.shuffle(deck)
    if len(deck) > 1 and previous_id and deck[0].asset_id == previous_id:
        for index in range(1, len(deck)):
            if deck[index].asset_id != previous_id:
                deck[0], deck[index] = deck[index], deck[0]
                break
    return deck


def _build_segments(
    options: PlanOptions,
    clips_by_id: dict[str, ClipInfo],
    locked: list[VideoSegment],
    total_frames: int,
    seed: int,
) -> list[VideoSegment]:
    pool = [
        clip
        for clip in options.clips
        if not clip.excluded and _clip_frames(clip, options.fps) > 0
    ]
    if not pool:
        raise FootageValidationError(
            "В пуле нет доступных видеофрагментов — загрузите видео в проект"
        )

    rng = random.Random(seed)
    block_frames = _desired_block_frames(options.bpm, options.fps)
    max_clip_frames = max(_clip_frames(clip, options.fps) for clip in pool)
    block_frames = max(1, min(block_frames, max_clip_frames))

    segments: list[VideoSegment] = list(locked)
    deck: list[ClipInfo] = []
    previous_id: str | None = None

    for interval_start, interval_end in _free_intervals(locked, total_frames, options.fps):
        cursor = interval_start
        while cursor < interval_end:
            slot_frames = min(block_frames, interval_end - cursor)
            slot_sec = slot_frames / options.fps
            if not deck:
                deck = _shuffle_pool(pool, rng, previous_id)

            chosen_index: int | None = None
            for index, clip in enumerate(deck):
                if clip.asset_id == previous_id and len(deck) > 1:
                    continue
                if _clip_frames(clip, options.fps) >= slot_frames:
                    chosen_index = index
                    break
            if chosen_index is None:
                # Every remaining clip is shorter than the block: stretch the longest one.
                longest_index = max(
                    range(len(deck)),
                    key=lambda i: _clip_frames(deck[i], options.fps),
                )
                chosen_index = longest_index
                chosen = deck.pop(chosen_index)
                clip_sec = max(1.0 / options.fps, chosen.duration_sec)
                speed = max(0.01, clip_sec / slot_sec)
                in_sec = 0.0
                out_sec = clip_sec
            else:
                chosen = deck.pop(chosen_index)
                speed = 1.0
                clip_frames = _clip_frames(chosen, options.fps)
                max_offset = max(0, clip_frames - slot_frames)
                offset_frames = rng.randint(0, max_offset) if max_offset > 0 else 0
                in_sec = offset_frames / options.fps
                out_sec = (offset_frames + slot_frames) / options.fps

            segments.append(
                VideoSegment(
                    asset_id=chosen.asset_id,
                    in_sec=in_sec,
                    out_sec=out_sec,
                    timeline_start=cursor / options.fps,
                    timeline_end=(cursor + slot_frames) / options.fps,
                    speed=speed,
                    transition="cut",
                )
            )
            previous_id = chosen.asset_id
            cursor += slot_frames

    segments.sort(key=lambda item: item.timeline_start)
    return segments


def lyrics_subtitle_events(
    lyrics: LyricsDocument,
    *,
    duration_sec: float,
    fragment_start_sec: float = 0.0,
) -> list[SubtitleEvent]:
    """Convert timed lyrics lines into EDL subtitle events.

    Timings are relative to the EDL fragment: a project fragment starting at
    ``fragment_start_sec`` shifts lyrics timestamps by that amount. Lines outside
    the fragment are dropped, and tiny overlaps are resolved the same way the
    planner does so the EDL contract always stays valid.
    """
    events: list[SubtitleEvent] = []
    fragment_start = max(0.0, float(fragment_start_sec or 0.0))
    previous_end = 0.0
    for line in lyrics.lines:
        start = max(0.0, line.start_ms / 1000.0 - fragment_start)
        end = min(duration_sec, line.end_ms / 1000.0 - fragment_start)
        if start >= duration_sec or end <= start:
            continue
        if start < previous_end - SUBTITLE_MAX_OVERLAP_SEC:
            start = previous_end
        # Round before validating; the planner historically stores 3-decimal seconds.
        start_r = round(start, 3)
        end_r = round(end, 3)
        if start_r < previous_end:
            start_r = previous_end
        if end_r - start_r < 0.05:
            continue
        events.append(SubtitleEvent(start=start_r, end=end_r, text=line.text))
        previous_end = end_r
    return events


def _subtitle_events(
    options: PlanOptions, duration_sec: float
) -> tuple[Hook | None, list[SubtitleEvent]]:
    events: list[SubtitleEvent] = []
    if options.lyrics is not None:
        events = lyrics_subtitle_events(
            options.lyrics,
            duration_sec=duration_sec,
            fragment_start_sec=float(getattr(options, "fragment_start_sec", 0.0) or 0.0),
        )

    hook_text = (options.hook_text or "").strip()
    if not hook_text and options.lyrics is not None and options.lyrics.lines:
        hook_text = options.lyrics.lines[0].text.strip()
    hook = None
    if hook_text:
        hook_end = min(max(1.0, 3.2), duration_sec)
        hook = Hook(text=hook_text, start=0.0, end=hook_end)
    return hook, events


def plan_edl(options: PlanOptions) -> PlanResult:
    if options.fps <= 0:
        raise FootageValidationError("FPS должен быть положительным")
    if options.duration_sec <= 0:
        raise FootageValidationError(
            "У трека нет длительности — дождитесь анализа или выберите другой трек"
        )
    if not options.audio_asset_id:
        raise FootageValidationError("У трека нет аудио-ассета")

    fragment_start = max(0.0, float(getattr(options, "fragment_start_sec", 0.0) or 0.0))
    total_frames = max(1, round(options.duration_sec * options.fps))
    duration_sec = total_frames / options.fps
    seed = options.seed if options.seed is not None else (
        (options.variant * 1009 + total_frames + int(fragment_start * 10)) % 2_147_483_647
    )
    clips_by_id = {clip.asset_id: clip for clip in options.clips}
    locked = _locked_segments(options, clips_by_id, total_frames)
    segments = _build_segments(options, clips_by_id, locked, total_frames, seed)
    if not segments:
        raise FootageValidationError("Не удалось собрать сегменты EDL")

    hook, events = _subtitle_events(options, duration_sec)
    style_id = options.default_style_id or DEFAULT_STYLE_ID
    extra_video_tracks: list[VideoTrack] = []
    audio_tracks: list[AudioTrack] = []
    overlays: list[dict] = []
    if options.existing_edl is not None:
        for track in options.existing_edl.video_tracks[1:]:
            kept_segments: list[VideoSegment] = []
            for seg in track.segments:
                if seg.timeline_start >= duration_sec - 1e-6:
                    continue
                end = min(seg.timeline_end, duration_sec)
                if end - seg.timeline_start < 0.05:
                    continue
                out_sec = seg.out_sec
                if end < seg.timeline_end:
                    delta = seg.timeline_end - end
                    out_sec = max(seg.in_sec + 0.05, seg.out_sec - delta)
                kept_segments.append(seg.model_copy(update={"timeline_end": end, "out_sec": out_sec}))
            extra_video_tracks.append(VideoTrack(name=track.name, segments=kept_segments))
        for at in options.existing_edl.audio_tracks:
            if at.in_sec >= duration_sec - 1e-6:
                continue
            end = min(at.out_sec, duration_sec)
            if end <= at.in_sec:
                continue
            audio_tracks.append(at.model_copy(update={"out_sec": end}))
        overlays = list(options.existing_edl.overlays)
    edl = EditDecisionList(
        edl_id=options.edl_id or f"edl-{options.track_id[:8]}-v{options.variant}",
        track_id=options.track_id,
        fps=options.fps,
        resolution=options.resolution,
        duration_sec=duration_sec,
        fragment=Fragment(start=fragment_start, end=fragment_start + duration_sec),
        audio=AudioTrack(
            asset_id=options.audio_asset_id,
            in_sec=fragment_start,
            out_sec=fragment_start + duration_sec,
            fade_in=0.2,
            fade_out=0.5,
            loudness_lufs=-14.0,
        ),
        audio_tracks=audio_tracks,
        video_tracks=[VideoTrack(name="main", segments=segments), *extra_video_tracks],
        subtitles=Subtitles(style_id=style_id, hook=hook, events=events),
        overlays=overlays,
        seed=seed,
    )
    return PlanResult(edl=edl, seed=seed, variant=options.variant)


def compile_edl(edl: EditDecisionList) -> dict[str, Any]:
    """Convert an EDL to exact frame boundaries for preview/render hand-off.

    Gaps in the main track are filled with synthetic black segments so the
    compiled/render manifest remains contiguous and full-duration.
    """
    fps = edl.fps
    total_frames = max(1, round(edl.duration_sec * fps))
    compiled_segments: list[dict[str, Any]] = []
    cuts_frames: list[int] = [0]
    expected_start = 0

    def _append(asset_id: str, in_sec: float, out_sec: float, speed: float, start_frame: int, end_frame: int) -> None:
        if end_frame <= start_frame:
            return
        compiled_segments.append(
            {
                "index": len(compiled_segments) + 1,
                "asset_id": asset_id,
                "in_sec": float(in_sec),
                "out_sec": float(out_sec),
                "speed": float(speed),
                "frames": end_frame - start_frame,
                "timeline_start_frame": start_frame,
                "timeline_end_frame": end_frame,
            }
        )
        cuts_frames.append(end_frame)

    for segment in edl.video_tracks[0].segments:
        start_frame = round(segment.timeline_start * fps)
        end_frame = round(segment.timeline_end * fps)
        if start_frame < expected_start or end_frame <= start_frame:
            raise EdlValidationError("Сегменты EDL должны быть отсортированы и без пересечений")
        if end_frame > total_frames:
            raise EdlValidationError("Сегмент EDL выходит за длительность")
        if start_frame > expected_start:
            gap_sec = (start_frame - expected_start) / fps
            _append("__gap_black__", 0.0, gap_sec, 1.0, expected_start, start_frame)
        _append(segment.asset_id, segment.in_sec, segment.out_sec, segment.speed, start_frame, end_frame)
        expected_start = end_frame

    if expected_start < total_frames:
        gap_sec = (total_frames - expected_start) / fps
        _append("__gap_black__", 0.0, gap_sec, 1.0, expected_start, total_frames)

    if not compiled_segments:
        _append("__gap_black__", 0.0, total_frames / fps, 1.0, 0, total_frames)

    if len(cuts_frames) == 1:
        cuts_frames.append(total_frames)
    return {
        "fps": fps,
        "duration_frames": total_frames,
        "duration_sec": round(total_frames / fps, 6),
        "cuts_frames": cuts_frames,
        "cuts_sec": [round(frame / fps, 6) for frame in cuts_frames],
        "segments": compiled_segments,
    }
