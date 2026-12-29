from __future__ import annotations

import json
import os
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.contracts import (
    EditDecisionList,
    ProjectManifest,
    QaReport,
    QaStatus,
    RenderAudioRef,
    RenderManifest,
    RenderRef,
    RenderSegment,
    RenderSubtitlesRef,
)
from app.db.models import Asset, Job, Project, Track, User, Workspace
from app.export.telegram import TelegramExporter
from app.footage.errors import EdlNotFound, EdlValidationError
from app.footage.planner import compile_edl
from app.footage.service import FootageService, edl_rel_path
from app.jobs.runtime import JobRuntime
from app.jobs.service import create_job
from app.media.probe import probe_media
from app.media.tools import find_ffmpeg_tool
from app.projects.service import ProjectService, SyncOutcome
from app.qa.service import evaluate_render
from app.render.ass import build_ass
from app.render.errors import RenderNotFound, RenderValidationError
from app.tracks.service import TrackService

ProgressCallback = Callable[[str, float], None]


@dataclass
class RenderVariantResult:
    variant: int
    video_path: str
    manifest_path: str
    qa_path: str
    ass_path: str
    manifest: RenderManifest
    qa: QaReport
    audio_path: str | None = None


@dataclass
class RenderJobResult:
    job_id: str
    variants: list[RenderVariantResult]
    manifest: ProjectManifest
    sync: SyncOutcome | None = None


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _ffmpeg_escape_filter_path(path: Path) -> str:
    # ffmpeg filter args are picky on Windows paths (colon/backslash escaping).
    raw = str(path.resolve()).replace("\\", "/")
    raw = raw.replace(":", "\\:")
    raw = raw.replace("'", "\\'")
    return raw


def _force_keyframes_expr(cuts_sec: list[float]) -> str:
    # Use periodic keyframes: robust across ffmpeg builds and long timelines.
    # (Per-cut eq(t,...) expressions can exceed ffmpeg expression limits.)
    _ = cuts_sec
    return "gte(t,n_forced*2)"


class RenderService:
    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        projects: ProjectService,
        tracks: TrackService,
        footage: FootageService,
        runtime: JobRuntime | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.projects = projects
        self.tracks = tracks
        self.footage = footage
        self.runtime = runtime

    # ------------------------------------------------------------------ paths
    def _project_dir(self, user: User, project: Project) -> Path:
        return self.projects.project_dir(user.id, project.id)

    def renders_dir(self, project_dir: Path) -> Path:
        return project_dir / "renders"

    def job_dir(self, project_dir: Path, job_id: str) -> Path:
        return self.renders_dir(project_dir) / job_id

    def variant_prefix(self, variant: int) -> str:
        return f"variant_{variant}"

    # ------------------------------------------------------------------ jobs
    def start_render(
        self,
        *,
        workspace: Workspace,
        track_id: str,
        variants: int = 1,
        seed: int | None = None,
        qa_strict: bool | None = None,
        output_mode: str = "video_audio",
    ) -> Job:
        if self.runtime is None:
            raise RuntimeError("JobRuntime is not configured")
        if variants < 1 or variants > 5:
            raise RenderValidationError("Количество вариантов должно быть от 1 до 5")
        track, project = self.tracks.get_track(workspace, track_id)
        active = self.db.scalar(
            select(Job)
            .where(
                Job.project_id == project.id,
                Job.type == "render_video",
                Job.status.in_(["queued", "running"]),
            )
            .order_by(Job.created_at.asc(), Job.id.asc())
        )
        if active is not None:
            payload = dict(active.payload_json or {})
            if str(payload.get("track_id") or "") == track.id:
                return active
        job = create_job(
            self.db,
            job_type="render_video",
            project_id=project.id,
            payload={
                "track_id": track.id,
                "variants": variants,
                "seed": seed,
                "qa_strict": bool(self.settings.qa_strict if qa_strict is None else qa_strict),
                "output_mode": output_mode if output_mode in {"video_audio", "audio_only", "both"} else "video_audio",
            },
        )
        self.runtime.submit(job.id, job.type)
        self.db.refresh(job)
        return job

    # ------------------------------------------------------------------ render
    def _load_edl(self, project_dir: Path, track_id: str) -> EditDecisionList:
        path = project_dir / edl_rel_path(track_id)
        if not path.is_file():
            raise EdlNotFound(track_id)
        try:
            edl = EditDecisionList.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise EdlValidationError(f"EDL повреждён: {exc}") from exc
        if edl.track_id != track_id:
            raise EdlValidationError("EDL относится к другому треку")
        return edl

    def _resolve_asset_file(self, project: Project, asset_id: str) -> tuple[Asset, Path]:
        asset = self.db.get(Asset, asset_id)
        if asset is None or asset.project_id != project.id:
            raise RenderValidationError(f"Ассет не найден в проекте: {asset_id}")
        source = self.settings.workspace_root / asset.local_path
        if not source.is_file():
            cached = self.settings.workspace_root / "cache" / asset.sha256
            if cached.is_file():
                source = cached
        if not source.is_file():
            raise RenderValidationError(f"Локальный файл ассета отсутствует: {asset.original_name or asset_id}")
        return asset, source

    def _encoder_candidates(self) -> list[str]:
        configured = (self.settings.render_encoder or "auto").strip().lower()
        if configured == "cpu":
            return ["libx264"]
        if configured in {"h264_nvenc", "nvenc"}:
            return ["h264_nvenc", "libx264"]
        # auto: prefer NVENC, then CPU
        return ["h264_nvenc", "libx264"]

    @staticmethod
    def _format_number(value: float) -> str:
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return "0" if text in {"", "-0"} else text

    @classmethod
    def _piecewise_linear_expr(cls, points: list[tuple[float, float]], *, time_var: str) -> str:
        ordered = sorted(points, key=lambda item: item[0])
        if not ordered:
            return "0"
        if len(ordered) == 1:
            return cls._format_number(ordered[0][1])
        last_time, last_value = ordered[-1]
        expr = cls._format_number(last_value)
        for index in range(len(ordered) - 2, -1, -1):
            t0, v0 = ordered[index]
            t1, v1 = ordered[index + 1]
            if abs(v1 - v0) < 1e-9:
                segment = cls._format_number(v0)
            else:
                dt = cls._format_number(t1 - t0)
                segment = (
                    f"({cls._format_number(v0)}+({cls._format_number(v1 - v0)})"
                    f"*({time_var}-{cls._format_number(t0)})/{dt})"
                )
            expr = f"if(lt({time_var},{cls._format_number(t1)}),{segment},{expr})"
        first_time, first_value = ordered[0]
        if first_time > 1e-9:
            expr = f"if(lt({time_var},{cls._format_number(first_time)}),{cls._format_number(first_value)},{expr})"
        return expr

    @classmethod
    def _keyframe_expr(
        cls,
        segment: Any,
        attr: str,
        *,
        time_var: str,
    ) -> str | None:
        points: list[tuple[float, float]] = []
        for keyframe in getattr(segment, "keyframes", None) or []:
            value = getattr(keyframe, attr, None)
            if value is None:
                continue
            points.append((float(keyframe.time), float(value)))
        if not points:
            return None
        return cls._piecewise_linear_expr(points, time_var=time_var)

    def _build_filter_complex(
        self,
        *,
        edl: EditDecisionList,
        source_labels: dict[str, str],
        ass_path: Path,
    ) -> str:
        width, height = edl.resolution
        fps = edl.fps
        parts: list[str] = []
        concat_inputs: list[str] = []
        main_track = edl.video_tracks[0]
        if not main_track.segments:
            for t in edl.video_tracks:
                if t.segments:
                    main_track = t
                    break
        overlay_tracks = [t for t in edl.video_tracks if t is not main_track]
        total_frames = max(1, round(edl.duration_sec * fps))

        def _append_black(index: int, frames: int) -> None:
            out = f"v{index}"
            dur = max(1, frames) / fps
            parts.append(
                f"color=c=black:s={width}x{height}:r={fps}:d={dur:.6f},format=yuv420p,setsar=1[{out}]"
            )
            concat_inputs.append(f"[{out}]")

        def _append_segment(index: int, segment: Any) -> None:
            label = source_labels[segment.asset_id]
            out = f"v{index}"
            speed = segment.speed if segment.speed > 0 else 1.0
            pos_x = float(getattr(segment, "pos_x", 0.0) or 0.0)
            pos_y = float(getattr(segment, "pos_y", 0.0) or 0.0)
            rot = float(getattr(segment, "rotation", 0.0) or 0.0)
            seg_scale = float(getattr(segment, "scale", 1.0) or 1.0)
            opacity = max(0.0, min(1.0, float(getattr(segment, "opacity", 1.0) or 0.0)))
            crop_top = max(0.0, min(45.0, float(getattr(segment, "crop_top", 0.0) or 0.0)))
            crop_bottom = max(0.0, min(45.0, float(getattr(segment, "crop_bottom", 0.0) or 0.0)))
            crop_left = max(0.0, min(45.0, float(getattr(segment, "crop_left", 0.0) or 0.0)))
            crop_right = max(0.0, min(45.0, float(getattr(segment, "crop_right", 0.0) or 0.0)))
            pos_x_expr = self._keyframe_expr(segment, "pos_x", time_var="t")
            pos_y_expr = self._keyframe_expr(segment, "pos_y", time_var="t")
            rot_expr = self._keyframe_expr(segment, "rotation", time_var="t")
            scale_expr = self._keyframe_expr(segment, "scale", time_var="t")
            opacity_expr = self._keyframe_expr(segment, "opacity", time_var="T")
            filters = [
                f"[{label}]trim=start={segment.in_sec:.6f}:end={segment.out_sec:.6f}",
                "setpts=PTS-STARTPTS",
            ]
            if abs(speed - 1.0) > 1e-3:
                filters.append(f"setpts=PTS/{speed:.6f}")
            # base cover crop
            filters.extend([
                f"scale={width}:{height}:force_original_aspect_ratio=increase",
                f"crop={width}:{height}",
            ])
            # user crop insets (percent of frame)
            if crop_top or crop_bottom or crop_left or crop_right:
                cw = max(2, int(width * (1.0 - (crop_left + crop_right) / 100.0)))
                ch = max(2, int(height * (1.0 - (crop_top + crop_bottom) / 100.0)))
                cx = int(width * (crop_left / 100.0))
                cy = int(height * (crop_top / 100.0))
                cw = min(cw, width - cx)
                ch = min(ch, height - cy)
                filters.append(f"crop={cw}:{ch}:{cx}:{cy}")
                filters.append(f"scale={width}:{height}")
            if scale_expr is not None:
                filters.append(
                    f"scale=w='max(2,iw*({scale_expr}))':h='max(2,ih*({scale_expr}))':eval=frame"
                )
            elif abs(seg_scale - 1.0) > 1e-3:
                sw = max(2, int(width * seg_scale))
                sh = max(2, int(height * seg_scale))
                filters.append(f"scale={sw}:{sh}")
            if rot_expr is not None:
                filters.append(
                    f"rotate='({rot_expr})*0.017453292519943295':fillcolor=black@0:ow=rotw(iw):oh=roth(ih)"
                )
            elif abs(rot) > 1e-3:
                filters.append(f"rotate={rot * 3.141592653589793 / 180.0}:fillcolor=black@0:ow=rotw(iw):oh=roth(ih)")
            has_transform = (
                pos_x_expr is not None
                or pos_y_expr is not None
                or scale_expr is not None
                or rot_expr is not None
                or opacity_expr is not None
                or abs(pos_x) > 1e-3
                or abs(pos_y) > 1e-3
                or abs(seg_scale - 1.0) > 1e-3
                or abs(rot) > 1e-3
                or opacity < 0.999
            )
            if has_transform:
                base = f"v{index}src"
                filters.extend(["setsar=1", f"fps={fps}", "format=rgba"])
                if opacity_expr is not None:
                    filters.append(
                        f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*({opacity_expr})'"
                    )
                elif opacity < 0.999:
                    filters.append(f"colorchannelmixer=aa={opacity:.3f}")
                filters[-1] = filters[-1] + f"[{base}]"
                parts.append(",".join(filters))
                # overlay transformed segment on black canvas
                parts.append(
                    f"color=c=black:s={width}x{height}:r={fps}:d={(max(0.001, (segment.timeline_end-segment.timeline_start))):.6f},format=rgba,setsar=1[v{index}bg]"
                )
                x_expr = pos_x_expr if pos_x_expr is not None else f"{pos_x:.3f}"
                y_expr = pos_y_expr if pos_y_expr is not None else f"{pos_y:.3f}"
                parts.append(
                    f"[v{index}bg][{base}]overlay=x='(W-w)/2+({x_expr})':y='(H-h)/2+({y_expr})':eof_action=pass,format=yuv420p[{out}]"
                )
            else:
                filters.extend(["setsar=1", f"fps={fps}", f"format=yuv420p[{out}]"])
                parts.append(",".join(filters))
            concat_inputs.append(f"[{out}]")

        expected_start = 0
        seg_idx = 0
        for segment in main_track.segments:
            start_frame = round(segment.timeline_start * fps)
            end_frame = round(segment.timeline_end * fps)
            if start_frame > expected_start:
                _append_black(seg_idx, start_frame - expected_start)
                seg_idx += 1
            _append_segment(seg_idx, segment)
            seg_idx += 1
            expected_start = end_frame
        if expected_start < total_frames:
            _append_black(seg_idx, total_frames - expected_start)
            seg_idx += 1
        if not concat_inputs:
            _append_black(seg_idx, total_frames)

        n = len(concat_inputs)
        parts.append(f"{''.join(concat_inputs)}concat=n={n}:v=1:a=0[vbase]")

        # Overlay extra video tracks (skeleton: placed at timeline_start/end).
        current = "vbase"
        ov_idx = 0
        for track in overlay_tracks:
            for segment in track.segments:
                if segment.asset_id not in source_labels:
                    continue
                label = source_labels[segment.asset_id]
                ov_in = f"ov{ov_idx}"
                ov_out = f"vov{ov_idx}"
                speed = segment.speed if segment.speed > 0 else 1.0
                pos_x = float(getattr(segment, "pos_x", 0.0) or 0.0)
                pos_y = float(getattr(segment, "pos_y", 0.0) or 0.0)
                rot = float(getattr(segment, "rotation", 0.0) or 0.0)
                seg_scale = float(getattr(segment, "scale", 1.0) or 1.0)
                crop_top = max(0.0, min(45.0, float(getattr(segment, "crop_top", 0.0) or 0.0)))
                crop_bottom = max(0.0, min(45.0, float(getattr(segment, "crop_bottom", 0.0) or 0.0)))
                crop_left = max(0.0, min(45.0, float(getattr(segment, "crop_left", 0.0) or 0.0)))
                crop_right = max(0.0, min(45.0, float(getattr(segment, "crop_right", 0.0) or 0.0)))
                local_time = f"(t-{segment.timeline_start:.6f})"
                pos_x_expr = self._keyframe_expr(segment, "pos_x", time_var=local_time)
                pos_y_expr = self._keyframe_expr(segment, "pos_y", time_var=local_time)
                rot_expr = self._keyframe_expr(segment, "rotation", time_var="t")
                scale_expr = self._keyframe_expr(segment, "scale", time_var="t")
                opacity_expr = self._keyframe_expr(segment, "opacity", time_var="T")
                filters = [
                    f"[{label}]trim=start={segment.in_sec:.6f}:end={segment.out_sec:.6f}",
                    "setpts=PTS-STARTPTS",
                ]
                if abs(speed - 1.0) > 1e-3:
                    filters.append(f"setpts=PTS/{speed:.6f}")
                opacity = max(0.0, min(1.0, float(getattr(segment, "opacity", 1.0) or 0.0)))
                filters.extend([
                    f"scale={width}:{height}:force_original_aspect_ratio=increase",
                    f"crop={width}:{height}",
                ])
                if crop_top or crop_bottom or crop_left or crop_right:
                    cw = max(2, int(width * (1.0 - (crop_left + crop_right) / 100.0)))
                    ch = max(2, int(height * (1.0 - (crop_top + crop_bottom) / 100.0)))
                    cx = int(width * (crop_left / 100.0))
                    cy = int(height * (crop_top / 100.0))
                    cw = min(cw, width - cx)
                    ch = min(ch, height - cy)
                    filters.append(f"crop={cw}:{ch}:{cx}:{cy}")
                    filters.append(f"scale={width}:{height}")
                if scale_expr is not None:
                    filters.append(
                        f"scale=w='max(2,iw*({scale_expr}))':h='max(2,ih*({scale_expr}))':eval=frame"
                    )
                elif abs(seg_scale - 1.0) > 1e-3:
                    sw = max(2, int(width * seg_scale))
                    sh = max(2, int(height * seg_scale))
                    filters.append(f"scale={sw}:{sh}")
                if rot_expr is not None:
                    filters.append(
                        f"rotate='({rot_expr})*0.017453292519943295':fillcolor=black@0:ow=rotw(iw):oh=roth(ih)"
                    )
                elif abs(rot) > 1e-3:
                    filters.append(f"rotate={rot * 3.141592653589793 / 180.0}:fillcolor=black@0:ow=rotw(iw):oh=roth(ih)")
                filters.extend(["setsar=1", f"fps={fps}", "format=rgba"])
                if opacity_expr is not None:
                    filters.append(
                        f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*({opacity_expr})'"
                    )
                else:
                    filters.append(f"colorchannelmixer=aa={opacity:.3f}")
                filters.append(f"setpts=PTS+{segment.timeline_start:.6f}/TB[{ov_in}]")
                parts.append(",".join(filters))
                x_expr = pos_x_expr if pos_x_expr is not None else f"{pos_x:.3f}"
                y_expr = pos_y_expr if pos_y_expr is not None else f"{pos_y:.3f}"
                parts.append(
                    f"[{current}][{ov_in}]overlay=x='(W-w)/2+({x_expr})':y='(H-h)/2+({y_expr})':eof_action=pass:enable='between(t,{segment.timeline_start:.6f},{segment.timeline_end:.6f})'[{ov_out}]"
                )
                current = ov_out
                ov_idx += 1

        # Burn subtitles (ASS) before FX so timeline effects apply to subtitles/text too.
        # Use a simple filename with cwd=out_dir to avoid Windows path escaping.
        ass_name = ass_path.name.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        parts.append(f"[{current}]ass=filename='{ass_name}'[vsub]")

        current = self._append_effect_overlays(edl=edl, current="vsub", parts=parts)
        parts.append(f"[{current}]copy[vout]")
        return ";".join(parts)

    def _append_effect_overlays(
        self,
        *,
        edl: EditDecisionList,
        current: str,
        parts: list[str],
    ) -> str:
        """Apply timeline FX overlays (blur/glow/fade) to the composed video stream.

        Overlays stay intentionally lightweight (plain dicts in EDL for backwards
        compatibility). Unknown effect names and malformed entries are ignored so
        existing projects keep rendering exactly as before.
        """

        def _clamp(value: float, low: float, high: float) -> float:
            return max(low, min(high, value))

        for index, overlay in enumerate(edl.overlays or []):
            if not isinstance(overlay, dict):
                continue
            kind = str(overlay.get("type") or "effect").strip().lower()
            if kind not in {"effect", "fx"}:
                continue
            name = str(overlay.get("name") or "").strip().lower()
            try:
                start = float(overlay.get("start", 0.0) or 0.0)
                end = float(overlay.get("end", 0.0) or 0.0)
                opacity = float(overlay.get("opacity", 1.0) if overlay.get("opacity") is not None else 1.0)
            except (TypeError, ValueError):
                continue
            if not (start == start and end == end and opacity == opacity):  # NaN guard
                continue
            start = _clamp(start, 0.0, edl.duration_sec)
            end = _clamp(end, 0.0, edl.duration_sec)
            opacity = _clamp(opacity, 0.0, 1.0)
            if end <= start + 1e-3 or opacity <= 0.01:
                continue
            enable = f"enable='between(t,{start:.6f},{end:.6f})'"
            out = f"vfx{index}"
            if "blur" in name or "размыт" in name:
                radius = 2.0 + opacity * 18.0
                parts.append(
                    f"[{current}]boxblur=luma_radius={radius:.3f}:luma_power=1:{enable}[{out}]"
                )
                current = out
            elif "glow" in name or "свеч" in name or "neon" in name:
                base = f"fxglow_base{index}"
                glow = f"fxglow_blur{index}"
                parts.append(f"[{current}]split[{base}][{glow}]")
                parts.append(f"[{glow}]gblur=sigma={6.0 + opacity * 18.0:.3f}[{glow}b]")
                parts.append(
                    f"[{base}][{glow}b]blend=all_mode=screen:all_opacity={opacity:.3f}:{enable}[{out}]"
                )
                current = out
            elif "fade" in name or "затемн" in name or "dim" in name:
                brightness = -0.18 * opacity
                parts.append(f"[{current}]eq=brightness={brightness:.3f}:{enable}[{out}]")
                current = out
        return current

    def _build_audio_filter(self, edl: EditDecisionList, *, extra_audio_labels: list[tuple[object, str]] | None = None) -> str:
        ain = edl.audio.in_sec
        aout = edl.audio.out_sec
        fade_in = max(0.0, float(edl.audio.fade_in))
        fade_out = max(0.0, float(edl.audio.fade_out))
        fade_out_start = max(0.0, (aout - ain) - fade_out)
        loudness = edl.audio.loudness_lufs
        primary_volume = max(0.0, min(4.0, float(getattr(edl.audio, "volume", 1.0) or 0.0)))
        parts = [
            (
                f"[0:a]atrim=start={ain:.6f}:end={aout:.6f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d={fade_in:.3f},"
                f"afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f},"
                f"volume={primary_volume:.3f},"
                f"loudnorm=I={loudness:.1f}:TP=-1.5:LRA=11[a0]"
            )
        ]
        mix_inputs = ["[a0]"]
        for i, (track, label) in enumerate(extra_audio_labels or [], start=1):
            at = track
            start = float(getattr(at, "in_sec", 0.0) or 0.0)
            end = float(getattr(at, "out_sec", 0.0) or 0.0)
            if end <= start:
                continue
            delay_ms = max(0, int(round(float(getattr(at, "timeline_start", 0.0) or 0.0) * 1000)))
            loud = float(getattr(at, "loudness_lufs", -14.0) or -14.0)
            fade_in_t = max(0.0, float(getattr(at, "fade_in", 0.0) or 0.0))
            fade_out_t = max(0.0, float(getattr(at, "fade_out", 0.0) or 0.0))
            fade_out_start_t = max(0.0, (end - start) - fade_out_t)
            volume = max(0.0, min(4.0, float(getattr(at, "volume", 1.0) or 0.0)))
            out = f"a{i}"
            parts.append(
                f"[{label}]atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d={fade_in_t:.3f},"
                f"afade=t=out:st={fade_out_start_t:.3f}:d={fade_out_t:.3f},"
                f"adelay={delay_ms}|{delay_ms},"
                f"volume={volume:.3f},"
                f"loudnorm=I={loud:.1f}:TP=-1.5:LRA=11[{out}]"
            )
            mix_inputs.append(f"[{out}]")
        if len(mix_inputs) == 1:
            parts.append("[a0]anull[aout]")
        else:
            parts.append(f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=2[aout]")
        return ";".join(parts)

    def _run_ffmpeg(self, cmd: list[str], *, timeout_sec: int = 600, cwd: Path | None = None) -> None:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
            cwd=str(cwd) if cwd is not None else None,
        )
        if completed.returncode != 0:
            stderr = (completed.stderr or completed.stdout or "").strip()
            tail = "\n".join(stderr.splitlines()[-20:])
            raise RenderValidationError(f"FFmpeg завершился с ошибкой:\n{tail[:2000]}")

    def _render_variant(
        self,
        *,
        ffmpeg: Path,
        project: Project,
        edl: EditDecisionList,
        compiled: dict[str, Any],
        variant: int,
        seed: int | None,
        out_dir: Path,
        project_dir: Path,
        output_mode: str = "video_audio",
    ) -> RenderVariantResult:
        prefix = self.variant_prefix(variant)
        project_dir = project_dir.resolve()
        out_dir = out_dir.resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        ass_path = out_dir / f"{prefix}.ass"
        video_tmp = out_dir / f"{prefix}.tmp.mp4"
        video_path = out_dir / f"{prefix}.mp4"
        manifest_path = out_dir / f"{prefix}.render_manifest.json"
        qa_path = out_dir / f"{prefix}.qa_report.json"

        # Subtitles
        ass = build_ass(edl)
        _atomic_write_text(ass_path, ass.text)

        # Inputs: primary audio [0], extra audio tracks, then unique video assets in stable order.
        _audio_asset, audio_source = self._resolve_asset_file(project, edl.audio.asset_id)
        audio_source = audio_source.resolve()

        extra_audio_sources: list[tuple[object, Path]] = []
        for at in (edl.audio_tracks or []):
            _a, src = self._resolve_asset_file(project, at.asset_id)
            extra_audio_sources.append((at, src.resolve()))

        video_ids: list[str] = []
        seen: set[str] = set()
        for track in edl.video_tracks:
            for segment in track.segments:
                if segment.asset_id not in seen:
                    seen.add(segment.asset_id)
                    video_ids.append(segment.asset_id)
        video_sources: dict[str, Path] = {}
        for asset_id in video_ids:
            _asset, source = self._resolve_asset_file(project, asset_id)
            video_sources[asset_id] = source.resolve()

        # ffmpeg input args
        cmd: list[str] = [str(ffmpeg), "-y", "-v", "error", "-i", str(audio_source)]
        extra_audio_labels: list[tuple[object, str]] = []
        input_index = 1
        for at, src in extra_audio_sources:
            cmd.extend(["-i", str(src)])
            extra_audio_labels.append((at, f"{input_index}:a"))
            input_index += 1

        if output_mode == "audio_only":
            audio_filter = self._build_audio_filter(edl, extra_audio_labels=extra_audio_labels)
            audio_tmp = out_dir / f"{prefix}.tmp.m4a"
            audio_path = out_dir / f"{prefix}.m4a"
            enc_cmd = list(cmd) + [
                "-filter_complex", audio_filter,
                "-map", "[aout]",
                "-c:a", "aac", "-b:a", "192k",
                "-t", f"{edl.duration_sec:.6f}",
                str(audio_tmp),
            ]
            self._run_ffmpeg(enc_cmd, cwd=out_dir)
            if not audio_tmp.is_file() or audio_tmp.stat().st_size == 0:
                raise RenderValidationError("FFmpeg не создал аудио-файл")
            os.replace(audio_tmp, audio_path)
            probe = probe_media(audio_path, self.settings, kind="audio")
            render_manifest = RenderManifest(
                job_id=str(uuid.uuid4()),
                variant=variant,
                fps=edl.fps,
                resolution=edl.resolution,
                duration_frames=int(compiled["duration_frames"]),
                duration_sec=float(compiled["duration_sec"]),
                encoder="aac",
                cuts_frames=[int(v) for v in compiled["cuts_frames"]],
                cuts_sec=[float(v) for v in compiled["cuts_sec"]],
                segments=[
                    RenderSegment(
                        index=int(item["index"]),
                        asset_id=str(item["asset_id"]),
                        in_sec=float(item["in_sec"]),
                        out_sec=float(item["out_sec"]),
                        frames=int(item["frames"]),
                        timeline_start_frame=int(item["timeline_start_frame"]),
                        timeline_end_frame=int(item["timeline_end_frame"]),
                    )
                    for item in compiled["segments"]
                ],
                audio=RenderAudioRef(asset_id=edl.audio.asset_id, in_sec=edl.audio.in_sec, out_sec=edl.audio.out_sec),
                subtitles=RenderSubtitlesRef(ass_sha256=None),
                models={"renderer": "ffmpeg", "encoder": "aac", "mode": "audio_only"},
            )
            qa = QaReport(
                job_id=render_manifest.job_id,
                variant=variant,
                status=QaStatus.PASS,
                score=1.0,
                checks=[],
                artifacts={"audio": "true"},
            )
            _atomic_write_text(manifest_path, _json_dumps(render_manifest.model_dump(mode="json", by_alias=True)))
            _atomic_write_text(qa_path, _json_dumps(qa.model_dump(mode="json")))
            return RenderVariantResult(
                variant=variant,
                video_path="",
                manifest_path=manifest_path.relative_to(project_dir).as_posix(),
                qa_path=qa_path.relative_to(project_dir).as_posix(),
                ass_path=ass_path.relative_to(project_dir).as_posix(),
                manifest=render_manifest,
                qa=qa,
                audio_path=audio_path.relative_to(project_dir).as_posix(),
            )
        source_labels: dict[str, str] = {}
        for asset_id in video_ids:
            cmd.extend(["-i", str(video_sources[asset_id])])
            source_labels[asset_id] = f"{input_index}:v"
            input_index += 1

        filter_complex = self._build_filter_complex(
            edl=edl, source_labels=source_labels, ass_path=ass_path
        )
        audio_filter = self._build_audio_filter(edl, extra_audio_labels=extra_audio_labels)
        full_filter = filter_complex + ";" + audio_filter

        cuts_sec = [float(value) for value in compiled["cuts_sec"]]
        keyframes = _force_keyframes_expr(cuts_sec)

        last_error: Exception | None = None
        for encoder in self._encoder_candidates():
            enc_cmd = list(cmd)
            enc_cmd.extend(
                [
                    "-filter_complex",
                    full_filter,
                    "-map",
                    "[vout]",
                    "-map",
                    "[aout]",
                    "-r",
                    str(edl.fps),
                    "-c:v",
                    encoder,
                ]
            )
            if encoder == "h264_nvenc":
                enc_cmd.extend(["-preset", "p4", "-cq", "23"])
            else:
                enc_cmd.extend(["-preset", "medium", "-crf", "20"])
            enc_cmd.extend(
                [
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    "-force_key_frames",
                    f"expr:{keyframes}",
                    "-t",
                    f"{edl.duration_sec:.6f}",
                    str(video_tmp),
                ]
            )
            try:
                self._run_ffmpeg(enc_cmd, cwd=out_dir)
                if not video_tmp.is_file() or video_tmp.stat().st_size == 0:
                    raise RenderValidationError("FFmpeg не создал выходной файл")
                os.replace(video_tmp, video_path)
                chosen_encoder = encoder
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                video_tmp.unlink(missing_ok=True)
                if encoder != "libx264":
                    continue
                raise
        else:
            raise RenderValidationError(f"Не удалось выполнить рендер: {last_error}")

        probe = probe_media(video_path, self.settings, kind="video")
        render_manifest = RenderManifest(
            job_id=str(uuid.uuid4()),  # stable per variant file; caller may override with job id
            variant=variant,
            fps=edl.fps,
            resolution=edl.resolution,
            duration_frames=int(compiled["duration_frames"]),
            duration_sec=float(compiled["duration_sec"]),
            encoder=chosen_encoder,
            cuts_frames=[int(v) for v in compiled["cuts_frames"]],
            cuts_sec=[float(v) for v in compiled["cuts_sec"]],
            segments=[
                RenderSegment(
                    index=int(item["index"]),
                    asset_id=str(item["asset_id"]),
                    in_sec=float(item["in_sec"]),
                    out_sec=float(item["out_sec"]),
                    frames=int(item["frames"]),
                    timeline_start_frame=int(item["timeline_start_frame"]),
                    timeline_end_frame=int(item["timeline_end_frame"]),
                )
                for item in compiled["segments"]
            ],
            audio=RenderAudioRef(
                asset_id=edl.audio.asset_id,
                in_sec=edl.audio.in_sec,
                out_sec=edl.audio.out_sec,
            ),
            subtitles=RenderSubtitlesRef(ass_sha256=None),
            models={"renderer": "ffmpeg", "encoder": chosen_encoder},
        )
        qa = evaluate_render(
            edl=edl,
            manifest=render_manifest,
            probe=probe,
            ffmpeg=ffmpeg,
            video_path=video_path,
            settings=self.settings,
        )

        # Contact sheet (best effort)
        contact_sheet_path = out_dir / f"{prefix}.contact_sheet.jpg"
        contact_sheet_rel: str | None = None
        try:
            self._run_ffmpeg(
                [
                    str(ffmpeg),
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(video_path),
                    "-vf",
                    "fps=1/3,scale=360:-2,tile=3x2",
                    "-frames:v",
                    "1",
                    str(contact_sheet_path),
                ],
                cwd=out_dir,
                timeout_sec=120,
            )
            if contact_sheet_path.is_file() and contact_sheet_path.stat().st_size > 0:
                contact_sheet_rel = contact_sheet_path.relative_to(project_dir).as_posix()
                qa = qa.model_copy(update={"artifacts": {**qa.artifacts, "contact_sheet": contact_sheet_rel}})
        except Exception:
            contact_sheet_path.unlink(missing_ok=True)

        rel_audio: str | None = None
        if output_mode == "both":
            try:
                audio_tmp = out_dir / f"{prefix}.tmp.m4a"
                audio_path = out_dir / f"{prefix}.m4a"
                # reuse first input as main audio; build simple audio-only command
                a_cmd: list[str] = [str(ffmpeg), "-y", "-v", "error", "-i", str(audio_source)]
                for _at, src in extra_audio_sources:
                    a_cmd.extend(["-i", str(src)])
                a_cmd.extend([
                    "-filter_complex", audio_filter,
                    "-map", "[aout]",
                    "-c:a", "aac", "-b:a", "192k",
                    "-t", f"{edl.duration_sec:.6f}",
                    str(audio_tmp),
                ])
                self._run_ffmpeg(a_cmd, cwd=out_dir)
                if audio_tmp.is_file() and audio_tmp.stat().st_size > 0:
                    os.replace(audio_tmp, audio_path)
                    rel_audio = audio_path.relative_to(project_dir).as_posix()
            except Exception:
                rel_audio = None

        _atomic_write_text(manifest_path, _json_dumps(render_manifest.model_dump(mode="json", by_alias=True)))
        _atomic_write_text(qa_path, _json_dumps(qa.model_dump(mode="json")))

        rel_video = video_path.relative_to(project_dir).as_posix()
        rel_manifest = manifest_path.relative_to(project_dir).as_posix()
        rel_qa = qa_path.relative_to(project_dir).as_posix()
        rel_ass = ass_path.relative_to(project_dir).as_posix()
        return RenderVariantResult(
            variant=variant,
            video_path=rel_video,
            manifest_path=rel_manifest,
            qa_path=rel_qa,
            ass_path=rel_ass,
            manifest=render_manifest,
            qa=qa,
            audio_path=rel_audio,
        )

    def run_render(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        track: Track,
        job_id: str,
        variants: int = 1,
        seed: int | None = None,
        qa_strict: bool = False,
        output_mode: str = "video_audio",
        progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        ffmpeg = find_ffmpeg_tool("ffmpeg", self.settings.ffmpeg_path)
        if ffmpeg is None:
            raise RenderValidationError("FFmpeg не найден. Установите FFmpeg или укажите ACF_FFMPEG_PATH")

        project_dir = self._project_dir(user, project).resolve()
        edl = self._load_edl(project_dir, track.id)
        compile_edl(edl)
        out_dir = self.job_dir(project_dir, job_id).resolve()

        results: list[RenderVariantResult] = []
        for index in range(variants):
            variant = index + 1
            if progress is not None:
                progress(f"rendering variant {variant}/{variants}", 0.05 + (index / max(1, variants)) * 0.8)
            variant_edl = edl
            variant_seed = seed if seed is None else seed + index
            if variant_seed is not None and variant_seed != edl.seed:
                # Keep EDL deterministic but record requested variant seed in manifest metadata.
                variant_edl = edl.model_copy(update={"seed": variant_seed})
            result = self._render_variant(
                ffmpeg=ffmpeg,
                project=project,
                edl=variant_edl,
                compiled=compile_edl(variant_edl),
                variant=variant,
                seed=variant_seed,
                out_dir=out_dir,
                project_dir=project_dir,
                output_mode=output_mode,
            )
            # Bind manifest/QA to actual render job id for traceability.
            result.manifest = result.manifest.model_copy(update={"job_id": job_id})
            result.qa = result.qa.model_copy(update={"job_id": job_id})
            _atomic_write_text(project_dir / result.manifest_path, _json_dumps(result.manifest.model_dump(mode="json", by_alias=True)))
            _atomic_write_text(project_dir / result.qa_path, _json_dumps(result.qa.model_dump(mode="json")))
            results.append(result)

        # Update project manifest with render refs (append).
        if progress is not None:
            progress("updating manifest", 0.92)

        def _mutate(current: ProjectManifest) -> bool:
            existing = list(current.renders)
            for item in results:
                ref = RenderRef(
                    job_id=job_id,
                    path=item.manifest_path,
                    variant=item.variant,
                    qa_status=item.qa.status,
                    video_path=item.video_path or None,
                    audio_path=item.audio_path,
                )
                existing = [r for r in existing if not (r.job_id == job_id and r.variant == item.variant)]
                existing.append(ref)
            current.renders = existing
            return True

        outcome, manifest = self.projects.mutate_manifest(
            user=user,
            workspace=workspace,
            project=project,
            mutate=_mutate,
            sync=True,
        )

        qa_failed = any(item.qa.status == QaStatus.FAIL for item in results)
        status = "failed" if (qa_strict and qa_failed) else "done"
        return {
            "job_id": job_id,
            "track_id": track.id,
            "status": status,
            "qa_strict": qa_strict,
            "variants": [
                {
                    "variant": item.variant,
                    "video_path": item.video_path,
                    "audio_path": item.audio_path,
                    "manifest_path": item.manifest_path,
                    "qa_path": item.qa_path,
                    "ass_path": item.ass_path,
                    "qa_status": item.qa.status.value,
                    "qa_score": item.qa.score,
                }
                for item in results
            ],
            "manifest": manifest.model_dump(mode="json"),
            "sync": outcome.to_dict() if outcome is not None else None,
        }

    # ------------------------------------------------------------------ queries
    def _resolve_render_job(self, workspace: Workspace, job_id: str) -> tuple[Job, Project]:
        job = self.db.get(Job, job_id)
        if job is None:
            raise RenderNotFound(job_id)
        project = self.db.get(Project, job.project_id)
        if project is None or project.deleted_at is not None or project.workspace_id != workspace.id:
            raise RenderNotFound(job_id)
        return job, project

    def get_render_report(
        self,
        *,
        user: User,
        workspace: Workspace,
        job_id: str,
        variant: int = 1,
    ) -> dict[str, Any]:
        _job, project = self._resolve_render_job(workspace, job_id)
        project_dir = self._project_dir(user, project)
        prefix = self.variant_prefix(variant)
        manifest_path = project_dir / "renders" / job_id / f"{prefix}.render_manifest.json"
        qa_path = project_dir / "renders" / job_id / f"{prefix}.qa_report.json"
        if not manifest_path.is_file() or not qa_path.is_file():
            raise RenderNotFound(f"{job_id} variant {variant}")
        manifest = RenderManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        qa = QaReport.model_validate_json(qa_path.read_text(encoding="utf-8"))
        video_path = project_dir / "renders" / job_id / f"{prefix}.mp4"
        audio_path = project_dir / "renders" / job_id / f"{prefix}.m4a"
        return {
            "job_id": job_id,
            "variant": variant,
            "manifest": manifest.model_dump(mode="json", by_alias=True),
            "qa": qa.model_dump(mode="json"),
            "video_url": f"/api/renders/{job_id}/file?variant={variant}" if video_path.is_file() else None,
            "audio_url": f"/api/renders/{job_id}/file?variant={variant}&kind=audio" if audio_path.is_file() else None,
        }

    def get_render_file_path(
        self,
        *,
        user: User,
        workspace: Workspace,
        job_id: str,
        variant: int = 1,
    ) -> Path:
        _job, project = self._resolve_render_job(workspace, job_id)
        project_dir = self._project_dir(user, project)
        path = project_dir / "renders" / job_id / f"{self.variant_prefix(variant)}.mp4"
        if not path.is_file():
            raise RenderNotFound(f"{job_id} variant {variant}")
        return path

    def get_render_audio_path(
        self,
        *,
        user: User,
        workspace: Workspace,
        job_id: str,
        variant: int = 1,
    ) -> Path:
        _job, project = self._resolve_render_job(workspace, job_id)
        project_dir = self._project_dir(user, project)
        path = project_dir / "renders" / job_id / f"{self.variant_prefix(variant)}.m4a"
        if not path.is_file():
            raise RenderNotFound(f"{job_id} variant {variant} audio")
        return path

    def get_contact_sheet_path(
        self,
        *,
        user: User,
        workspace: Workspace,
        job_id: str,
        variant: int = 1,
    ) -> Path:
        _job, project = self._resolve_render_job(workspace, job_id)
        project_dir = self._project_dir(user, project)
        path = project_dir / "renders" / job_id / f"{self.variant_prefix(variant)}.contact_sheet.jpg"
        if not path.is_file():
            raise RenderNotFound(f"{job_id} variant {variant} contact sheet")
        return path

    def get_render_export_paths(
        self,
        *,
        user: User,
        workspace: Workspace,
        job_id: str,
        variant: int = 1,
    ) -> dict[str, Path]:
        job, project = self._resolve_render_job(workspace, job_id)
        project_dir = self._project_dir(user, project)
        prefix = self.variant_prefix(variant)
        base = project_dir / "renders" / job_id
        paths: dict[str, Path] = {
            f"{prefix}.mp4": base / f"{prefix}.mp4",
            f"{prefix}.m4a": base / f"{prefix}.m4a",
            f"{prefix}.render_manifest.json": base / f"{prefix}.render_manifest.json",
            f"{prefix}.qa_report.json": base / f"{prefix}.qa_report.json",
            f"{prefix}.ass": base / f"{prefix}.ass",
            f"{prefix}.contact_sheet.jpg": base / f"{prefix}.contact_sheet.jpg",
        }
        # Include promo plan for the rendered track when available.
        track_id = str((job.payload_json or {}).get("track_id") or "")
        if track_id:
            promo = project_dir / "tracks" / track_id / "promo_plan.json"
            if promo.is_file():
                paths["promo_plan.json"] = promo
        return paths

    def export_to_drive(
        self,
        *,
        user: User,
        workspace: Workspace,
        job_id: str,
        variant: int = 1,
        qa_strict: bool = False,
    ) -> dict[str, Any]:
        report = self.get_render_report(user=user, workspace=workspace, job_id=job_id, variant=variant)
        qa = report.get("qa") or {}
        if qa_strict and str(qa.get("status") or "") == "fail":
            raise RenderValidationError("Экспорт заблокирован: QA статус fail (QA_STRICT=true)")

        job, project = self._resolve_render_job(workspace, job_id)
        if not project.drive_folder_id:
            # Ensure project is synced/has Drive folder.
            self.projects.sync_project(user=user, workspace=workspace, project=project)
            self.db.refresh(project)
        if not project.drive_folder_id:
            raise RenderValidationError("У проекта нет папки в Google Drive. Подключите Google Drive и синхронизируйте проект.")

        paths = self.get_render_export_paths(user=user, workspace=workspace, job_id=job_id, variant=variant)
        uploaded: list[dict[str, Any]] = []
        with self.projects.drive.client(user) as client:
            renders_folder = client.find_folder(project.drive_folder_id, "renders")
            if renders_folder is None:
                renders_folder = client.create_folder("renders", project.drive_folder_id)
            job_folder = client.find_folder(renders_folder.id, job_id)
            if job_folder is None:
                job_folder = client.create_folder(job_id, renders_folder.id)
            for name, path in paths.items():
                if not path.is_file():
                    continue
                mime = "application/octet-stream"
                if name.endswith(".mp4"):
                    mime = "video/mp4"
                elif name.endswith(".json"):
                    mime = "application/json"
                elif name.endswith(".ass"):
                    mime = "text/plain"
                elif name.endswith(".jpg"):
                    mime = "image/jpeg"
                existing = client.find_child(job_folder.id, name)
                data = path.read_bytes()
                file = client.upload_file(
                    job_folder.id,
                    name,
                    data,
                    mime,
                    file_id=existing.id if existing is not None else None,
                )
                uploaded.append(file.to_dict())
        return {
            "job_id": job_id,
            "variant": variant,
            "drive_folder_id": project.drive_folder_id,
            "uploaded": uploaded,
        }

    def export_to_telegram(
        self,
        *,
        user: User,
        workspace: Workspace,
        job_id: str,
        variant: int = 1,
        qa_strict: bool = False,
        chat_id: str | None = None,
    ) -> dict[str, Any]:
        report = self.get_render_report(user=user, workspace=workspace, job_id=job_id, variant=variant)
        qa = report.get("qa") or {}
        qa_status = str(qa.get("status") or "")
        if qa_strict and qa_status == "fail":
            raise RenderValidationError("Экспорт заблокирован: QA статус fail (QA_STRICT=true)")

        video_path = self.get_render_file_path(user=user, workspace=workspace, job_id=job_id, variant=variant)
        job, project = self._resolve_render_job(workspace, job_id)
        track_id = str((job.payload_json or {}).get("track_id") or "")
        caption_lines = [f"ACF render {job_id} v{variant}", f"QA: {qa_status or 'unknown'}"]
        if track_id:
            promo_path = self._project_dir(user, project) / "tracks" / track_id / "promo_plan.json"
            if promo_path.is_file():
                try:
                    promo = json.loads(promo_path.read_text(encoding="utf-8"))
                    hook = str(promo.get("video_hook") or "").strip()
                    post = str(promo.get("post_caption") or "").strip()
                    if hook:
                        caption_lines.append(f"Hook: {hook}")
                    if post:
                        caption_lines.append(post)
                except Exception:
                    pass
        caption = "\n\n".join([line for line in caption_lines if line.strip()])

        exporter = TelegramExporter(self.settings)
        result = exporter.send_video(video_path=video_path, caption=caption, chat_id=chat_id)
        return {
            "job_id": job_id,
            "variant": variant,
            "ok": result.ok,
            "chat_id": result.chat_id,
            "message_id": result.message_id,
        }
