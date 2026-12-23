from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.contracts.edl import EditDecisionList, VideoSegment, VideoTrack
from app.db.models import Asset, Project, Track, User, Workspace
from app.drive.client import DriveClient
from app.drive.service import DriveService
from app.jobs.runtime import JobCancelled, JobContext, JobHandler
from app.lyrics.service import LyricsService
from app.motion.service import MotionService
from app.projects.service import ProjectService
from app.promo.service import PromoService
from app.security.crypto import TokenCipher
from app.tracks.service import TrackService


def _find_npx() -> str | None:
    return shutil.which("npx") or shutil.which("npx.cmd")


def _find_browser_executable() -> str | None:
    candidates = [
        os.environ.get("ACF_REMOTION_BROWSER_EXECUTABLE"),
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        shutil.which("msedge"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return str(Path(c))
    return None


def make_render_motion_overlay_handler(
    *,
    cipher: TokenCipher,
    oauth: Any,
    drive_factory: Callable[[str], DriveClient],
) -> JobHandler:
    def handle(ctx: JobContext) -> dict[str, Any]:
        payload = dict(ctx.payload or {})
        track_id = str(payload.get("track_id") or "")
        format_name = str(payload.get("format") or "webm").lower().strip()
        if format_name not in {"webm", "mp4"}:
            format_name = "webm"
        attach_to_timeline = bool(payload.get("attach_to_timeline", False))

        project = ctx.db.get(Project, ctx.project_id)
        if project is None or project.deleted_at is not None:
            raise RuntimeError("Проект не найден")
        track = ctx.db.get(Track, track_id)
        if track is None or track.project_id != project.id:
            raise RuntimeError("Трек не найден")
        workspace = ctx.db.get(Workspace, project.workspace_id)
        if workspace is None:
            raise RuntimeError("Workspace не найден")
        user = ctx.db.get(User, workspace.user_id)
        if user is None:
            raise RuntimeError("Пользователь не найден")

        ctx.progress("preparing", 0.05)
        ctx.check_cancelled()

        drive = DriveService(
            db=ctx.db,
            settings=ctx.settings,
            cipher=cipher,
            oauth=oauth,
            drive_factory=drive_factory,
        )
        projects = ProjectService(
            db=ctx.db,
            settings=ctx.settings,
            device_id=ctx.settings.device_id or f"worker-{uuid.uuid4().hex[:8]}",
            drive=drive,
        )
        tracks = TrackService(db=ctx.db, settings=ctx.settings, projects=projects)
        lyrics = LyricsService(settings=ctx.settings, projects=projects, tracks=tracks)
        promo = PromoService(db=ctx.db, settings=ctx.settings, projects=projects, tracks=tracks)
        motion = MotionService(db=ctx.db, settings=ctx.settings, projects=projects, tracks=tracks, lyrics=lyrics, promo=promo)

        motion_input, motion_rel = motion.build_and_save_input(workspace=workspace, user=user, track_id=track.id)
        ctx.progress("motion input ready", 0.15)
        ctx.check_cancelled()

        npx = _find_npx()
        if npx is None:
            raise RuntimeError("npx/Node.js не найден. Установите Node.js и выполните npm install в папке remotion/.")

        remotion_dir = (ctx.settings.workspace_root.parent / "remotion").resolve()
        # In packaged/dev runs workspace_root may be .../workspace; remotion is next to repo root.
        if not remotion_dir.exists():
            # fallback: repo root relative to this file
            remotion_dir = (Path(__file__).resolve().parents[2] / "remotion")
        if not remotion_dir.exists():
            raise RuntimeError("Папка remotion/ не найдена")

        project_dir = projects.project_dir(user.id, project.id).resolve()
        out_dir = project_dir / "motion" / track.id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_name = "motion_overlay.webm" if format_name == "webm" else "motion_overlay.mp4"
        out_path = (out_dir / out_name).resolve()
        props_path = (project_dir / motion_rel).resolve()
        if not props_path.is_file():
            raise RuntimeError(f"Remotion props JSON не найден: {props_path}")

        # Remotion runs with cwd=remotion_dir, so all path arguments must be absolute.
        if (remotion_dir / "node_modules").exists():
            cmd = [npx, "--no-install", "remotion", "render", "src/index.ts", "ACFMotion", str(out_path), f"--props={props_path}"]
        else:
            cmd = [npx, "--yes", "remotion", "render", "src/index.ts", "ACFMotion", str(out_path), f"--props={props_path}"]
        browser = _find_browser_executable()
        if browser:
            cmd += [f"--browser-executable={browser}"]
        if format_name == "webm":
            cmd += ["--codec=vp8", "--pixel-format=yuva420p", "--image-format=png"]
        else:
            cmd += ["--codec=h264"]

        ctx.progress("rendering remotion", 0.25)
        try:
            completed = subprocess.run(
                cmd,
                cwd=str(remotion_dir),
                capture_output=True,
                text=True,
                timeout=600,
                check=False,
                shell=False,
            )
        except JobCancelled:
            raise
        except Exception as exc:
            raise RuntimeError(f"Не удалось запустить Remotion: {exc}") from exc

        if completed.returncode != 0:
            stderr = (completed.stderr or completed.stdout or "").strip()
            tail = "\n".join(stderr.splitlines()[-20:])
            raise RuntimeError(f"Remotion render failed:\n{tail[:2000]}")

        if not out_path.is_file() or out_path.stat().st_size == 0:
            raise RuntimeError("Remotion не создал выходной файл")

        # Register as project asset for timeline/editor use.
        data = out_path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        existing = (
            ctx.db.query(Asset)
            .filter(Asset.project_id == project.id, Asset.sha256 == sha)
            .one_or_none()
        )
        if existing is None:
            workspace_root = ctx.settings.workspace_root.resolve()
            asset = Asset(
                project_id=project.id,
                kind="video",
                role="source",
                original_name=out_name,
                local_path=out_path.relative_to(workspace_root).as_posix(),
                sha256=sha,
                size_bytes=len(data),
                mime="video/webm" if format_name == "webm" else "video/mp4",
                status="ready",
                meta_json={"source": "remotion_motion_overlay", "track_id": track.id, "motion_input_path": motion_rel},
            )
            ctx.db.add(asset)
            ctx.db.commit()
            ctx.db.refresh(asset)
            asset_id = asset.id
        else:
            asset_id = existing.id

        attached = False
        if attach_to_timeline:
            try:
                edl_path = project_dir / "tracks" / track.id / "edl.json"
                if edl_path.is_file():
                    edl = EditDecisionList.model_validate_json(edl_path.read_text(encoding="utf-8"))
                    overlay_seg = VideoSegment.model_validate(
                        {
                            "asset_id": asset_id,
                            "in": 0.0,
                            "out": float(motion_input.duration_sec),
                            "timeline_start": 0.0,
                            "timeline_end": float(min(motion_input.duration_sec, edl.duration_sec)),
                            "opacity": 1.0,
                        }
                    )
                    # Replace a previous generated overlay instead of stacking duplicates.
                    edl.video_tracks = [
                        item for item in edl.video_tracks if item.name != "motion_overlay"
                    ]
                    edl.video_tracks.append(VideoTrack(name="motion_overlay", segments=[overlay_seg]))
                    edl_path.write_text(json.dumps(edl.model_dump(mode="json", by_alias=True), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    attached = True
            except Exception:
                attached = False

        ctx.progress("done", 1.0)
        rel_out = out_path.relative_to(project_dir).as_posix()
        return {
            "track_id": track.id,
            "motion_input_path": motion_rel,
            "overlay_path": rel_out,
            "overlay_asset_id": asset_id,
            "format": format_name,
            "duration_sec": motion_input.duration_sec,
            "attached_to_timeline": attached,
        }

    return handle
