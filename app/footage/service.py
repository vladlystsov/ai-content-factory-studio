from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import uuid
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.contracts import (
    AssetKind,
    EditDecisionList,
    FootageAnalysis,
    FootageAnalyzeRequest,
    FootageItem,
    FootagePatch,
    FootagePlanRequest,
    JobStatus,
    LyricsDocument,
    PreviewData,
    ProjectManifest,
    SubtitleEvent,
)
from app.contracts.project import EdlRef
from app.db.models import Asset, Job, Project, Track, User, Workspace
from app.footage.analyze import analyze_video
from app.footage.errors import (
    EdlNotFound,
    EdlValidationError,
    FootageNotFound,
    FootageValidationError,
)
from app.footage.planner import ClipInfo, PlanOptions, compile_edl, plan_edl
from app.jobs.runtime import JobRuntime
from app.jobs.service import create_job
from app.media.tools import find_ffmpeg_tool
from app.projects.service import ProjectService, SyncOutcome
from app.tracks.service import TrackService

ProgressCallback = Callable[[str, float], None]


@dataclass
class EdlBundle:
    edl: EditDecisionList
    path: str
    version: int
    manifest: ProjectManifest
    sync: SyncOutcome | None = None


def footage_meta_rel_path() -> str:
    return "footage/metadata.json"


def edl_rel_path(track_id: str) -> str:
    return f"tracks/{track_id}/edl.json"


class FootageService:
    """File-backed footage metadata, auto-plan and EDL persistence.

    Footage flags/analysis live in `footage/metadata.json`; the current EDL per
    track lives in `tracks/<track_id>/edl.json` with `edl.vN.json` backups and
    a pointer in `project.json` for the active track.
    """

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        projects: ProjectService,
        tracks: TrackService,
        runtime: JobRuntime | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.projects = projects
        self.tracks = tracks
        self.runtime = runtime

    # ------------------------------------------------------------------ paths
    def _project_dir(self, user: User, project: Project) -> Path:
        return self.projects.project_dir(user.id, project.id)

    def _meta_path(self, project_dir: Path) -> Path:
        return project_dir / footage_meta_rel_path()

    def _track_dir(self, project_dir: Path, track_id: str) -> Path:
        return project_dir / "tracks" / track_id

    def _edl_path(self, project_dir: Path, track_id: str) -> Path:
        return project_dir / edl_rel_path(track_id)

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    # ------------------------------------------------------------------ metadata
    def _load_meta(self, project_dir: Path) -> dict[str, Any]:
        path = self._meta_path(project_dir)
        if not path.is_file():
            return {"assets": {}}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise FootageValidationError(f"{footage_meta_rel_path()} повреждён: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("assets"), dict):
            raise FootageValidationError(f"{footage_meta_rel_path()} имеет неверный формат")
        return payload

    def _save_meta(self, project_dir: Path, meta: dict[str, Any]) -> None:
        self._atomic_write(
            self._meta_path(project_dir),
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        )

    @staticmethod
    def _asset_entry(meta: dict[str, Any], asset_id: str) -> dict[str, Any]:
        assets = meta.setdefault("assets", {})
        entry = assets.get(asset_id)
        if not isinstance(entry, dict):
            entry = {}
            assets[asset_id] = entry
        entry.setdefault("favorite", False)
        entry.setdefault("excluded", False)
        entry.setdefault("locked", False)
        return entry

    def _video_assets(self, project: Project) -> list[Asset]:
        return list(
            self.db.scalars(
                select(Asset)
                .where(Asset.project_id == project.id, Asset.kind == AssetKind.VIDEO.value)
                .order_by(Asset.created_at.asc(), Asset.id.asc())
            )
        )

    def _footage_item(self, asset: Asset, entry: dict[str, Any] | None) -> FootageItem:
        data = entry or {}
        analysis: FootageAnalysis | None = None
        raw_analysis = data.get("analysis")
        if isinstance(raw_analysis, dict):
            try:
                analysis = FootageAnalysis.model_validate(raw_analysis)
            except ValidationError:
                analysis = None
        stream_url = f"/api/assets/{asset.id}/stream"
        # Poster JPEG built once by FFmpeg on first request; the old value
        # pointed at the full video stream and forced the browser to decode
        # the original on every footage card / storyboard thumbnail.
        thumb_url = f"/api/assets/{asset.id}/thumb"
        return FootageItem(
            asset_id=asset.id,
            name=asset.original_name or asset.id,
            stream_url=stream_url,
            thumb_url=thumb_url,
            duration_sec=max(0.0, float(asset.duration_sec or 0.0)),
            width=asset.width,
            height=asset.height,
            fps=asset.fps,
            analysis=analysis,
            analyzed=analysis is not None,
            favorite=bool(data.get("favorite", False)),
            excluded=bool(data.get("excluded", False)),
            locked=bool(data.get("locked", False)),
        )

    # ------------------------------------------------------------------ query
    def list_footage(
        self, *, user: User, workspace: Workspace, project: Project
    ) -> list[FootageItem]:
        project_dir = self._project_dir(user, project)
        meta = self._load_meta(project_dir)
        entries = meta.get("assets", {})
        return [
            self._footage_item(asset, entries.get(asset.id))
            for asset in self._video_assets(project)
        ]

    def _owned_video_asset(
        self, workspace: Workspace, project: Project, asset_id: str
    ) -> Asset:
        asset = self.db.get(Asset, asset_id)
        if asset is None or asset.project_id != project.id:
            raise FootageNotFound(asset_id)
        owner = self.db.get(Project, asset.project_id)
        if owner is None or owner.deleted_at is not None or owner.workspace_id != workspace.id:
            raise FootageNotFound(asset_id)
        if asset.kind != AssetKind.VIDEO.value:
            raise FootageValidationError("Футаж можно выбрать только из видео-ассета")
        return asset

    def update_footage(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        asset_id: str,
        patch: FootagePatch,
    ) -> FootageItem:
        asset = self._owned_video_asset(workspace, project, asset_id)
        project_dir = self._project_dir(user, project)
        meta = self._load_meta(project_dir)
        entry = self._asset_entry(meta, asset.id)
        fields = patch.model_dump(exclude_unset=True, exclude_none=True)
        if not fields:
            raise FootageValidationError("Нет полей для обновления футажа")
        for key, value in fields.items():
            entry[key] = bool(value)
        self._save_meta(project_dir, meta)
        return self._footage_item(asset, entry)

    # ------------------------------------------------------------------ analyze job
    def _active_job_for_type(
        self, project_id: str, job_type: str, predicate: Callable[[dict[str, Any]], bool] | None = None
    ) -> Job | None:
        rows = self.db.scalars(
            select(Job)
            .where(
                Job.project_id == project_id,
                Job.type == job_type,
                Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
            )
            .order_by(Job.created_at.asc(), Job.id.asc())
        )
        for job in rows:
            if predicate is None or predicate(dict(job.payload_json or {})):
                return job
        return None

    def start_analysis(
        self,
        *,
        workspace: Workspace,
        project: Project,
        request: FootageAnalyzeRequest,
    ) -> Job:
        if self.runtime is None:
            raise RuntimeError("JobRuntime is not configured")
        project = self.projects.get_project(workspace, project.id)
        active = self._active_job_for_type(project.id, "analyze_footage")
        if active is not None:
            return active
        job = create_job(
            self.db,
            job_type="analyze_footage",
            project_id=project.id,
            payload={
                "asset_ids": request.asset_ids,
                "force": request.force,
            },
        )
        self.runtime.submit(job.id, job.type)
        self.db.refresh(job)
        return job

    def run_analysis(
        self,
        *,
        user: User,
        project: Project,
        asset_ids: list[str] | None = None,
        force: bool = True,
        progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        project_dir = self._project_dir(user, project)
        meta = self._load_meta(project_dir)
        assets = self._video_assets(project)
        if asset_ids:
            wanted = set(asset_ids)
            known = {asset.id for asset in assets}
            missing = sorted(wanted - known)
            if missing:
                raise FootageValidationError(
                    "Видео-ассеты не найдены в проекте: " + ", ".join(missing)
                )
            assets = [asset for asset in assets if asset.id in wanted]

        analyzed = 0
        skipped = 0
        total = max(1, len(assets))
        for index, asset in enumerate(assets):
            entry = self._asset_entry(meta, asset.id)
            if not force and isinstance(entry.get("analysis"), dict):
                skipped += 1
                continue
            analysis = analyze_video(
                name=asset.original_name or asset.id,
                sha256=asset.sha256 or "",
                width=asset.width,
                height=asset.height,
                fps=asset.fps,
                duration_sec=asset.duration_sec,
            )
            entry["analysis"] = analysis.model_dump(mode="json")
            analyzed += 1
            if progress is not None:
                progress("analyzing footage", (index + 1) / total * 0.9)
        self._save_meta(project_dir, meta)
        if progress is not None:
            progress("saving metadata", 0.95)
        return {
            "analyzed": analyzed,
            "skipped": skipped,
            "total": len(assets),
            "footage": len(self._video_assets(project)),
        }

    # ------------------------------------------------------------------ plan job
    def _owned_track(self, workspace: Workspace, track_id: str) -> tuple[Track, Project]:
        return self.tracks.get_track(workspace, track_id)

    def start_plan(
        self,
        *,
        workspace: Workspace,
        track_id: str,
        request: FootagePlanRequest,
        regenerate: bool = False,
    ) -> Job:
        if self.runtime is None:
            raise RuntimeError("JobRuntime is not configured")
        track, project = self._owned_track(workspace, track_id)
        active = self._active_job_for_type(
            project.id,
            "plan_footage",
            lambda payload: str(payload.get("track_id") or "") == track.id,
        )
        if active is not None:
            return active
        job = create_job(
            self.db,
            job_type="plan_footage",
            project_id=project.id,
            payload={
                "track_id": track.id,
                "variant": request.variant,
                "seed": request.seed,
                "keep_locked": request.keep_locked,
                "regenerate": regenerate,
                "duration_limit_sec": request.duration_limit_sec,
                "start_sec": request.start_sec,
                "start_mode": request.start_mode,
                "allow_fallback_background": request.allow_fallback_background,
                "background_mode": request.background_mode,
            },
        )
        self.runtime.submit(job.id, job.type)
        self.db.refresh(job)
        return job

    def _load_lyrics(self, project_dir: Path, track_id: str) -> LyricsDocument | None:
        path = project_dir / "lyrics" / track_id / "lyrics.json"
        if not path.is_file():
            return None
        try:
            return LyricsDocument.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError):
            return None

    def run_plan(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        track: Track,
        variant: int = 1,
        seed: int | None = None,
        keep_locked: bool = True,
        regenerate: bool = False,
        duration_limit_sec: float | None = None,
        start_sec: float | None = None,
        start_mode: str = "start",
        allow_fallback_background: bool = False,
        background_mode: str = "auto",
        progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        project_dir = self._project_dir(user, project)
        manifest = self.tracks.get_manifest(user.id, project.id)
        existing = self._read_edl_optional(project_dir, track.id)
        if seed is None:
            if regenerate and existing is not None and existing.seed is not None:
                seed = existing.seed + 1
            else:
                seed = (
                    variant * 1009 + zlib.crc32(track.id.encode("utf-8"))
                ) % 2_147_483_647

        if progress is not None:
            progress("collecting footage", 0.1)
        meta = self._load_meta(project_dir)
        entries = meta.get("assets", {})
        clips: list[ClipInfo] = []
        for asset in self._video_assets(project):
            entry = entries.get(asset.id) if isinstance(entries.get(asset.id), dict) else {}
            analysis_raw = entry.get("analysis") if entry else None
            analysis = (
                FootageAnalysis.model_validate(analysis_raw)
                if isinstance(analysis_raw, dict)
                else None
            )
            duration = float(asset.duration_sec or 0.0)
            if duration <= 0:
                continue
            clips.append(
                ClipInfo(
                    asset_id=asset.id,
                    duration_sec=duration,
                    favorite=bool(entry.get("favorite", False)),
                    excluded=bool(entry.get("excluded", False)),
                    locked=bool(entry.get("locked", False)),
                    motion=analysis.motion if analysis else 0.5,
                    brightness=analysis.brightness if analysis else 0.5,
                )
            )
        want_mood = background_mode == "mood"
        want_auto_fallback = background_mode == "auto" and allow_fallback_background
        if want_mood or (not clips and want_auto_fallback):
            fallback = self._ensure_fallback_background(
                project_dir=project_dir,
                project=project,
                track=track,
                duration_sec=float(duration_limit_sec or track.duration_sec or 30.0),
                width=int(manifest.settings.resolution[0]),
                height=int(manifest.settings.resolution[1]),
            )
            if fallback is not None:
                if want_mood:
                    clips = [fallback]
                else:
                    clips.append(fallback)
        if not clips:
            if background_mode == "mood":
                raise FootageValidationError(
                    "Не удалось создать mood-фон. Проверьте, что FFmpeg установлен и доступен."
                )
            raise FootageValidationError(
                "В видео-пуле нет клипов с известной длительностью — загрузите видео или выберите mood-фон"
            )

        audio_asset = self.db.get(Asset, track.asset_id)
        if audio_asset is None:
            raise FootageValidationError("Аудио-ассет трека не найден")
        full_duration = float(track.duration_sec or audio_asset.duration_sec or 0.0)
        duration_sec = full_duration
        fragment_start_sec = 0.0
        if start_sec is not None:
            fragment_start_sec = max(0.0, min(float(start_sec), max(0.0, full_duration - 1.0)))
        elif start_mode in {"chorus", "auto"}:
            try:
                analysis, _path, _version, _warning = self.tracks.analysis_bundle(
                    user=user, project=project, track=track
                )
            except Exception:
                analysis = None
            if analysis and analysis.sections:
                preferred = {"chorus", "hook", "drop", "refrain"}
                picked = None
                for section in analysis.sections:
                    label = str(getattr(section, "label", "") or "").lower()
                    if any(name in label for name in preferred):
                        picked = section
                        break
                if picked is None and start_mode == "auto" and len(analysis.sections) > 1:
                    picked = analysis.sections[min(1, len(analysis.sections) - 1)]
                if picked is not None:
                    fragment_start_sec = max(0.0, float(getattr(picked, "start", 0.0) or 0.0))
        if duration_limit_sec is not None:
            duration_sec = min(max(5.0, float(duration_limit_sec)), max(1.0, full_duration - fragment_start_sec))
        else:
            duration_sec = max(1.0, full_duration - fragment_start_sec)
        fragment_start_sec = max(0.0, min(fragment_start_sec, max(0.0, full_duration - duration_sec)))
        fps = int(manifest.settings.fps)
        resolution = manifest.settings.resolution
        if progress is not None:
            progress("planning cuts", 0.4)
        result = plan_edl(
            PlanOptions(
                track_id=track.id,
                duration_sec=duration_sec,
                fps=fps,
                resolution=resolution,
                audio_asset_id=audio_asset.id,
                bpm=track.bpm,
                clips=clips,
                default_style_id=manifest.settings.default_style_id,
                hook_text=track.title or None,
                lyrics=self._load_lyrics(project_dir, track.id),
                existing_edl=existing if keep_locked else None,
                edl_id=existing.edl_id if existing is not None else str(uuid.uuid4()),
                variant=variant,
                seed=seed,
                keep_locked=keep_locked,
                fragment_start_sec=fragment_start_sec,
            )
        )
        if progress is not None:
            progress("writing edl", 0.8)
        bundle = self._persist_edl(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            edl=result.edl,
            existing=existing,
        )
        compiled = compile_edl(bundle.edl)
        return {
            "track_id": track.id,
            "edl_id": bundle.edl.edl_id,
            "path": bundle.path,
            "version": bundle.version,
            "variant": variant,
            "seed": result.seed,
            "segments": len(bundle.edl.video_tracks[0].segments),
            "cuts_sec": compiled["cuts_sec"],
            "duration_sec": bundle.edl.duration_sec,
            "manifest": bundle.manifest.model_dump(mode="json"),
        }

    def _ensure_fallback_background(
        self,
        *,
        project_dir: Path,
        project: Project,
        track: Track,
        duration_sec: float,
        width: int,
        height: int,
    ) -> ClipInfo | None:
        """Generate a simple mood background when no footage clips exist."""
        ffmpeg = find_ffmpeg_tool("ffmpeg", self.settings.ffmpeg_path)
        if ffmpeg is None:
            return None

        mood = (track.mood or "").lower().strip()
        bpm = float(track.bpm or 0.0)
        key_note = (getattr(track, "key_note", None) or "").lower().strip()
        key_mode = (getattr(track, "key_mode", None) or "").lower().strip()
        key = f"{key_note} {key_mode}".strip()
        # Simple keyword hint from lyrics (if present)
        lyrics_hint = ""
        try:
            lyrics_path = self._track_dir(project_dir, track.id) / "lyrics.json"
            if lyrics_path.is_file():
                payload = json.loads(lyrics_path.read_text(encoding="utf-8"))
                lyrics_hint = " ".join((line.get("text") or "") for line in (payload.get("lines") or [])[:20]).lower()
        except Exception:
            lyrics_hint = ""

        # Base palettes by mood
        palette = {
            "energetic": ("#5a1a6a", "#1a0824"),
            "happy": ("#5a6a1a", "#1a220a"),
            "aggressive": ("#7a1a20", "#22070a"),
            "dark": ("#1a1f2a", "#07090d"),
            "melancholic": ("#1f3558", "#0a1422"),
            "sad": ("#1f3558", "#0a1422"),
            "calm": ("#1f5a4a", "#0a1f1a"),
            "romantic": ("#6a1f45", "#220a18"),
            "dreamy": ("#3a3f7a", "#12142a"),
            "epic": ("#6a3a12", "#221206"),
            "chill": ("#1f5a4a", "#0a1f1a"),
            "neutral": ("#2a3550", "#0b1018"),
        }
        color, color2 = palette.get(mood, ("#2a3550", "#0b1018"))

        # Tonality (key): minor -> colder, major -> warmer (keep visible color)
        is_minor = "minor" in key or key.endswith(" m") or key.endswith("m")
        is_major = "major" in key
        if is_minor:
            # deepen but don't go near-black
            color2 = "#0a0d18"
        elif is_major and mood in {"happy", "energetic", "romantic", "calm", "dreamy"}:
            warm = {"energetic": "#6a2a7a", "happy": "#7a7a22", "romantic": "#7a2a55", "calm": "#2a7a66", "dreamy": "#4a4f9a"}
            color = warm.get(mood, color)

        # Speed (bpm): fast -> more contrast, slow -> deeper but still colored
        if bpm >= 130:
            if mood in {"dark", "aggressive", "melancholic", "sad"}:
                color = "#4a1830"
            elif mood in {"happy", "energetic"}:
                color = "#7a2a8a"
        elif 0 < bpm <= 85:
            color2 = "#0a1020"

        # Text keywords (light heuristic, RU/EN)
        text = lyrics_hint
        if any(k in text for k in ["love", "любов", "сердц", "heart"]):
            color = "#6a2048" if not is_minor else "#3a1830"
        if any(k in text for k in ["night", "ноч", "dark", "тьма", "темн"]):
            color = "#1a2450"
            color2 = "#070a18"
        if any(k in text for k in ["sun", "солн", "light", "свет", "dream", "мечт"]) and not is_minor:
            color = "#4a5a24"

        # Final safety
        if not isinstance(color, str) or not color.startswith("#"):
            color = "#2a3550"
        if not isinstance(color2, str) or not color2.startswith("#"):
            color2 = "#0b1018"
        safe_dur = max(10.0, min(float(duration_sec or 30.0), 120.0))
        sig = hashlib.sha256(f"{mood}|{bpm}|{key}|{color}|{color2}|v2".encode()).hexdigest()[:10]
        name = f"auto_bg_{(track.mood or 'neutral').lower()}_{sig}_{width}x{height}.mp4"
        rel = Path("assets") / "generated" / name
        out_path = project_dir / rel
        out_path.parent.mkdir(parents=True, exist_ok=True)

        if not out_path.is_file() or out_path.stat().st_size == 0:
            cmd = [
                str(ffmpeg), "-y", "-v", "error",
                "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:r=30",
                "-f", "lavfi", "-i", f"color=c={color2}:s={width}x{height}:r=30",
                "-filter_complex",
                "[0:v][1:v]blend=all_mode=normal:all_opacity=0.35,format=yuv420p[v]",
                "-map", "[v]",
                "-t", f"{safe_dur:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                "-pix_fmt", "yuv420p",
                str(out_path),
            ]
            try:
                completed = subprocess.run(cmd, capture_output=True, text=True)
                if completed.returncode != 0 or not out_path.is_file():
                    cmd2 = [
                        str(ffmpeg), "-y", "-v", "error",
                        "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:r=30",
                        "-t", f"{safe_dur:.3f}",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                        "-pix_fmt", "yuv420p",
                        str(out_path),
                    ]
                    subprocess.run(cmd2, capture_output=True, text=True)
            except Exception:
                return None

        if not out_path.is_file() or out_path.stat().st_size == 0:
            return None

        sha = hashlib.sha256(out_path.read_bytes()).hexdigest()
        stat = out_path.stat()
        try:
            workspace_rel = out_path.resolve().relative_to(self.settings.workspace_root.resolve()).as_posix()
        except Exception:
            workspace_rel = out_path.as_posix()
        existing = self.db.scalar(
            select(Asset).where(Asset.project_id == project.id, Asset.sha256 == sha)
        )
        if existing is None:
            existing = self.db.scalar(
                select(Asset).where(
                    Asset.project_id == project.id,
                    Asset.local_path.in_([workspace_rel, rel.as_posix()]),
                )
            )
        if existing is None:
            asset = Asset(
                id=str(uuid.uuid4()),
                project_id=project.id,
                kind=AssetKind.VIDEO,
                original_name=name,
                mime="video/mp4",
                size_bytes=stat.st_size,
                sha256=sha,
                local_path=workspace_rel,
                drive_file_id=None,
                duration_sec=safe_dur,
                width=width,
                height=height,
                fps=30.0,
                meta_json={"generated": True, "purpose": "mood_background", "mood": track.mood},
            )
            self.db.add(asset)
            self.db.flush()
            existing = asset
        else:
            existing.duration_sec = safe_dur
            existing.width = width
            existing.height = height
            existing.fps = 30.0
            existing.local_path = workspace_rel
            existing.size_bytes = stat.st_size
            existing.sha256 = sha
            if not existing.mime:
                existing.mime = "video/mp4"
            self.db.add(existing)
            self.db.flush()

        return ClipInfo(
            asset_id=existing.id,
            duration_sec=safe_dur,
            favorite=False,
            excluded=False,
            locked=False,
            motion=0.1,
            brightness=0.3,
        )

    # ------------------------------------------------------------------ EDL store
    def _read_edl_optional(self, project_dir: Path, track_id: str) -> EditDecisionList | None:
        path = self._edl_path(project_dir, track_id)
        if not path.is_file():
            return None
        try:
            edl = EditDecisionList.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError) as exc:
            raise EdlValidationError(f"edl.json повреждён: {exc}") from exc
        if edl.track_id != track_id:
            raise EdlValidationError("edl.json относится к другому треку")
        return edl

    def _edl_version(self, project_dir: Path, track_id: str) -> int:
        track_dir = self._track_dir(project_dir, track_id)
        if not self._edl_path(project_dir, track_id).is_file():
            return 0
        backups: list[int] = []
        for path in track_dir.glob("edl.v*.json"):
            suffix = path.stem.removeprefix("edl.v")
            if suffix.isdigit():
                backups.append(int(suffix))
        return (max(backups) if backups else 0) + 1

    def _write_edl_file(
        self,
        project_dir: Path,
        track_id: str,
        edl: EditDecisionList,
        *,
        existing: EditDecisionList | None,
    ) -> int:
        track_dir = self._track_dir(project_dir, track_id)
        current = self._edl_path(project_dir, track_id)
        previous_version = self._edl_version(project_dir, track_id)
        if existing is not None and current.is_file() and previous_version > 0:
            shutil.copy2(current, track_dir / f"edl.v{previous_version}.json")
        new_version = previous_version + 1 if current.is_file() or existing is not None else 1
        self._atomic_write(current, edl.model_dump_json(indent=2, by_alias=True) + "\n")
        return new_version

    def _update_manifest(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        track: Track,
        edl: EditDecisionList,
        version: int,
        sync: bool,
    ) -> tuple[ProjectManifest, SyncOutcome | None]:
        ref = EdlRef(id=edl.edl_id, path=edl_rel_path(track.id), version=version)
        manifest = self.tracks.get_manifest(user.id, project.id)
        is_active = (
            manifest.track is None
            or manifest.track.asset_id == track.asset_id
            or (manifest.analysis is not None and manifest.analysis.track_id == track.id)
        )
        if not is_active:
            return manifest, None

        def _mutate(current: ProjectManifest) -> bool:
            current.edl = ref
            return True

        outcome, manifest = self.projects.mutate_manifest(
            user=user,
            workspace=workspace,
            project=project,
            mutate=_mutate,
            sync=sync,
        )
        return manifest, outcome

    def _validated_edl(
        self,
        *,
        project: Project,
        track: Track,
        edl: EditDecisionList,
    ) -> None:
        if edl.track_id != track.id:
            raise EdlValidationError("EDL относится к другому треку")
        audio = self.db.get(Asset, edl.audio.asset_id)
        if audio is None or audio.project_id != project.id:
            raise EdlValidationError("Аудио-ассет EDL не найден в проекте")
        if audio.kind != AssetKind.AUDIO.value:
            raise EdlValidationError("Аудио EDL должно ссылаться на аудио-ассет")
        if audio.id != track.asset_id:
            raise EdlValidationError("Аудио EDL должно совпадать с аудио-треком")
        duration = float(track.duration_sec or audio.duration_sec or 0.0)
        if duration > 0 and edl.fragment.end > duration + 0.05:
            raise EdlValidationError("Фрагмент EDL выходит за длительность трека")

        video_ids = {
            segment.asset_id
            for track_item in edl.video_tracks
            for segment in track_item.segments
        }
        videos = {
            asset.id: asset
            for asset in self.db.scalars(
                select(Asset).where(
                    Asset.project_id == project.id,
                    Asset.id.in_(video_ids) if video_ids else False,
                )
            )
        }
        for asset_id in video_ids:
            asset = videos.get(asset_id)
            if asset is None:
                raise EdlValidationError(f"Видео-ассет EDL не найден в проекте: {asset_id}")
            if asset.kind != AssetKind.VIDEO.value:
                raise EdlValidationError("Видео-дорожка EDL ссылается не на видео-ассет")
            asset_duration = float(asset.duration_sec or 0.0)
            if asset_duration > 0:
                for track_item in edl.video_tracks:
                    for segment in track_item.segments:
                        if segment.asset_id == asset_id and segment.out_sec > asset_duration + 0.05:
                            raise EdlValidationError(
                                "Сегмент EDL выходит за длительность видео-ассета"
                            )
        compile_edl(edl)

    def _persist_edl(
        self,
        *,
        user: User,
        workspace: Workspace,
        project: Project,
        track: Track,
        edl: EditDecisionList,
        existing: EditDecisionList | None,
        sync: bool = True,
    ) -> EdlBundle:
        self._validated_edl(project=project, track=track, edl=edl)
        project_dir = self._project_dir(user, project)
        version = self._write_edl_file(project_dir, track.id, edl, existing=existing)
        manifest, outcome = self._update_manifest(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            edl=edl,
            version=version,
            sync=sync,
        )
        return EdlBundle(
            edl=edl,
            path=edl_rel_path(track.id),
            version=version,
            manifest=manifest,
            sync=outcome,
        )

    def get_edl(self, *, user: User, workspace: Workspace, track_id: str) -> EdlBundle:
        track, project = self._owned_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        edl = self._read_edl_optional(project_dir, track.id)
        if edl is None:
            raise EdlNotFound(track_id)
        version = max(1, self._edl_version(project_dir, track.id))
        manifest = self.tracks.get_manifest(user.id, project.id)
        return EdlBundle(
            edl=edl,
            path=edl_rel_path(track.id),
            version=version,
            manifest=manifest,
        )

    def save_edl(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
        edl: EditDecisionList,
        sync: bool = True,
    ) -> EdlBundle:
        track, project = self._owned_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        existing = self._read_edl_optional(project_dir, track.id)
        return self._persist_edl(
            user=user,
            workspace=workspace,
            project=project,
            track=track,
            edl=edl,
            existing=existing,
            sync=sync,
        )

    # ------------------------------------------------------------------ preview
    def preview_data(self, *, user: User, workspace: Workspace, track_id: str) -> PreviewData:
        bundle = self.get_edl(user=user, workspace=workspace, track_id=track_id)
        edl = bundle.edl
        events: list[SubtitleEvent] = []
        if edl.subtitles.hook is not None:
            hook = edl.subtitles.hook
            events.append(SubtitleEvent(start=hook.start, end=hook.end, text=hook.text))
        events.extend(edl.subtitles.events)
        events.sort(key=lambda item: (item.start, item.end))
        proxy_urls = {
            asset_id: f"/api/assets/{asset_id}/proxy"
            for asset_id in sorted(
                {
                    segment.asset_id
                    for video_track in edl.video_tracks
                    for segment in video_track.segments
                }
            )
        }
        return PreviewData(
            edl=edl,
            subtitle_events=events,
            proxy_urls=proxy_urls,
            proxies_ready=all(
                self.proxy_path(asset_id).is_file() for asset_id in proxy_urls
            ),
            audio_url=f"/api/assets/{edl.audio.asset_id}/stream",
        )

    def proxy_path(self, asset_id: str) -> Path:
        return self.settings.workspace_root / "cache" / "proxies" / asset_id / "540p.mp4"

    def ensure_asset_in_workspace(self, workspace: Workspace, asset_id: str) -> Asset:
        asset = self.db.get(Asset, asset_id)
        if asset is None:
            raise FootageNotFound(asset_id)
        project = self.db.get(Project, asset.project_id)
        if project is None or project.deleted_at is not None or project.workspace_id != workspace.id:
            raise FootageNotFound(asset_id)
        return asset

    def start_proxy(
        self, *, workspace: Workspace, track_id: str
    ) -> Job:
        if self.runtime is None:
            raise RuntimeError("JobRuntime is not configured")
        track, project = self._owned_track(workspace, track_id)
        active = self._active_job_for_type(
            project.id,
            "preview_proxy",
            lambda payload: str(payload.get("track_id") or "") == track.id,
        )
        if active is not None:
            return active
        job = create_job(
            self.db,
            job_type="preview_proxy",
            project_id=project.id,
            payload={"track_id": track.id},
        )
        self.runtime.submit(job.id, job.type)
        self.db.refresh(job)
        return job

    def build_proxies(
        self,
        *,
        user: User,
        project: Project,
        track_id: str | None = None,
        progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        project_dir = self._project_dir(user, project)
        asset_ids: set[str] | None = None
        if track_id:
            edl = self._read_edl_optional(project_dir, track_id)
            if edl is not None:
                asset_ids = {
                    segment.asset_id
                    for video_track in edl.video_tracks
                    for segment in video_track.segments
                }
        assets = [
            asset
            for asset in self._video_assets(project)
            if asset_ids is None or asset.id in asset_ids
        ]
        ffmpeg = find_ffmpeg_tool("ffmpeg", self.settings.ffmpeg_path)
        proxies: dict[str, str] = {}
        errors: dict[str, str] = {}
        total = max(1, len(assets))
        for index, asset in enumerate(assets):
            if progress is not None:
                progress(f"building proxy {index + 1}/{len(assets)}", index / total)
            destination = self.proxy_path(asset.id)
            if destination.is_file() and destination.stat().st_size > 0:
                proxies[asset.id] = f"cache/proxies/{asset.id}/540p.mp4"
                continue
            source = self.settings.workspace_root / asset.local_path
            if not source.is_file():
                cached = self.settings.workspace_root / "cache" / asset.sha256
                if cached.is_file():
                    source = cached
                else:
                    errors[asset.id] = "локальный файл ассета отсутствует"
                    continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            tmp = destination.with_name(f"{destination.name}.tmp.mp4")
            built = False
            if ffmpeg is not None:
                try:
                    completed = subprocess.run(
                        [
                            str(ffmpeg),
                            "-y",
                            "-v",
                            "error",
                            "-i",
                            str(source),
                            "-vf",
                            "scale=-2:540",
                            "-c:v",
                            "libx264",
                            "-preset",
                            "ultrafast",
                            "-crf",
                            "28",
                            "-an",
                            "-movflags",
                            "+faststart",
                            str(tmp),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=120,
                        check=False,
                    )
                    if completed.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
                        os.replace(tmp, destination)
                        built = True
                    else:
                        tmp.unlink(missing_ok=True)
                except (OSError, subprocess.SubprocessError):
                    tmp.unlink(missing_ok=True)
            if not built:
                # Fallback keeps the preview path usable even without FFmpeg
                # (fixture clips are already 540x960).
                try:
                    shutil.copy2(source, tmp)
                    os.replace(tmp, destination)
                except OSError as exc:
                    tmp.unlink(missing_ok=True)
                    errors[asset.id] = str(exc)
                    continue
            proxies[asset.id] = f"cache/proxies/{asset.id}/540p.mp4"
        if progress is not None:
            progress("proxies ready", 0.98)
        return {"proxies": proxies, "count": len(proxies), "errors": errors}

    def proxy_file_for(self, asset_id: str) -> Path:
        return self.proxy_path(asset_id)
