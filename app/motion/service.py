from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.contracts.motion import MotionRenderInput, MotionScene
from app.contracts.project import ensure_relative_path
from app.db.models import User, Workspace
from app.llm.client import LLMError, generate_json, parse_json_object
from app.lyrics.service import LyricsService
from app.projects.service import ProjectService
from app.promo.service import PromoService
from app.tracks.service import TrackService


class MotionService:
    """Builds deterministic motion-render inputs from existing ACF artifacts."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        projects: ProjectService,
        tracks: TrackService,
        lyrics: LyricsService,
        promo: PromoService,
    ) -> None:
        self.db = db
        self.settings = settings
        self.projects = projects
        self.tracks = tracks
        self.lyrics = lyrics
        self.promo = promo

    def motion_input_rel_path(self, track_id: str) -> str:
        return f"motion/{track_id}/motion_input.json"

    def build_input(self, *, workspace: Workspace, user: User, track_id: str) -> MotionRenderInput:
        track, project = self.tracks.get_track(workspace, track_id)

        duration = float(track.duration_sec or 0.0)
        settings_json = project.settings_json if isinstance(project.settings_json, dict) else {}
        fps = int(settings_json.get("fps") or 30)
        width = int(settings_json.get("width") or 1080)
        height = int(settings_json.get("height") or 1920)
        resolution = (width, height)

        # Analysis (optional)
        analysis_obj = None
        beats: list[float] = []
        sections: list[dict[str, Any]] = []
        mood = (track.mood or None)
        try:
            analysis_obj, _rel, _rev, _ver = self.tracks.analysis_bundle(user=user, project=project, track=track)
        except Exception:
            analysis_obj = None
        if analysis_obj is not None:
            duration = duration or float(analysis_obj.duration_sec or 0.0)
            beats = [float(b) for b in (analysis_obj.beat_times or [])]
            sections = [
                {"label": s.label, "start_sec": float(s.start), "end_sec": float(s.end)}
                for s in (analysis_obj.sections or [])
            ]
            if not mood and analysis_obj.mood and analysis_obj.mood.primary:
                mood = analysis_obj.mood.primary

        # Lyrics (optional)
        lyrics_lines: list[dict[str, Any]] = []
        try:
            bundle = self.lyrics.get(user=user, workspace=workspace, track_id=track.id)
            doc = bundle.document
            for line in (doc.lines or []):
                lyrics_lines.append({
                    "id": line.id,
                    "start_sec": round(line.start_ms / 1000.0, 3),
                    "end_sec": round(line.end_ms / 1000.0, 3),
                    "text": line.text,
                })
        except Exception:
            lyrics_lines = []

        # Promo (optional)
        promo_payload: dict[str, Any] | None = None
        try:
            bundle = self.promo.get_promo(user=user, workspace=workspace, track_id=track.id)
            promo_payload = bundle.plan.model_dump(mode="json")
        except Exception:
            promo_payload = None

        if duration <= 0:
            # fallback: last lyric or 30s
            duration = max(float(x["end_sec"]) for x in lyrics_lines) if lyrics_lines else 30.0

        palette = _palette_for_mood(mood)
        scenes = _build_scenes(
            title=track.title or "Untitled",
            artist=track.artist,
            duration_sec=duration,
            lyrics=lyrics_lines,
            promo=promo_payload,
        )

        return MotionRenderInput(
            track_id=track.id,
            title=track.title,
            artist=track.artist,
            duration_sec=duration,
            fps=fps,
            resolution=resolution,
            mood=mood,
            palette=palette,
            audio_asset_id=track.asset_id,
            lyrics=lyrics_lines,
            beats=beats,
            sections=sections,
            promo=promo_payload,
            scenes=scenes,
        )

    def build_and_save_input(self, *, workspace: Workspace, user: User, track_id: str) -> tuple[MotionRenderInput, str]:
        motion = self.build_input(workspace=workspace, user=user, track_id=track_id)
        return self.save_input(workspace=workspace, user=user, track_id=track_id, motion=motion)

    def save_input(self, *, workspace: Workspace, user: User, track_id: str, motion: MotionRenderInput) -> tuple[MotionRenderInput, str]:
        track, project = self.tracks.get_track(workspace, track_id)
        project_dir = self.projects.project_dir(user.id, project.id)
        rel = ensure_relative_path(self.motion_input_rel_path(track.id))
        path = project_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(motion.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return motion, rel

    def build_input_with_llm(self, *, workspace: Workspace, user: User, track_id: str) -> tuple[MotionRenderInput, dict[str, Any]]:
        base = self.build_input(workspace=workspace, user=user, track_id=track_id)
        system = (
            "You create motion overlay plans for a music video editor. "
            "Return ONLY a JSON object. Use only these templates: "
            "title_card, lyric_line, progress_bar, beat_pulse, lower_third, outro_card. "
            "Keep scenes within duration_sec. Do not invent files or external assets."
        )
        user_prompt = {
            "task": "compose_motion_plan",
            "constraints": {
                "max_scenes": 60,
                "allowed_templates": ["title_card","lyric_line","progress_bar","beat_pulse","lower_third","outro_card"],
                "duration_sec": base.duration_sec,
                "fps": base.fps,
                "resolution": list(base.resolution),
            },
            "input": {
                "title": base.title,
                "artist": base.artist,
                "mood": base.mood,
                "duration_sec": base.duration_sec,
                "lyrics": (base.lyrics or [])[:40],
                "beats_count": len(base.beats or []),
                "sections": (base.sections or [])[:20],
                "promo": base.promo,
            },
            "output_schema": {
                "scenes": [
                    {"id":"string","template":"title_card","start_sec":0.0,"end_sec":1.0,"text":"optional","data":{}}
                ],
                "palette": ["#RRGGBB"]
            }
        }
        try:
            result = generate_json(settings=self.settings, system=system, user=json.dumps(user_prompt, ensure_ascii=False))
            payload = parse_json_object(result.text)
            scenes_raw = payload.get("scenes")
            if not isinstance(scenes_raw, list):
                raise LLMError("LLM motion plan missing scenes[]")
            scenes: list[MotionScene] = []
            allowed = {"title_card","lyric_line","progress_bar","beat_pulse","lower_third","outro_card"}
            for i, item in enumerate(scenes_raw[:60]):
                if not isinstance(item, dict):
                    continue
                template = str(item.get("template") or "").strip()
                if template not in allowed:
                    continue
                start = float(item.get("start_sec", 0.0) or 0.0)
                end = float(item.get("end_sec", start + 0.2) or (start + 0.2))
                start = max(0.0, min(start, base.duration_sec))
                end = max(start + 0.05, min(end, base.duration_sec))
                scenes.append(MotionScene(
                    id=str(item.get("id") or f"llm-scene-{i+1}"),
                    template=template,  # type: ignore[arg-type]
                    start_sec=round(start, 3),
                    end_sec=round(end, 3),
                    text=(str(item.get("text")) if item.get("text") is not None else None),
                    data=item.get("data") if isinstance(item.get("data"), dict) else {},
                ))
            if not scenes:
                raise LLMError("LLM motion plan produced no valid scenes")
            palette = payload.get("palette") if isinstance(payload.get("palette"), list) else base.palette
            palette = [str(x) for x in palette if isinstance(x, str)][:6] or base.palette
            motion = base.model_copy(update={"scenes": scenes, "palette": palette})
            meta = {"used_llm": True, "provider": result.provider, "model": result.model, "fallback": False}
            return motion, meta
        except Exception as exc:
            meta = {"used_llm": False, "fallback": True, "error": str(exc)}
            return base, meta


def _palette_for_mood(mood: str | None) -> list[str]:
    m = (mood or "neutral").lower().strip()
    palettes = {
        "energetic": ["#5A1A6A", "#1A0824", "#F2D14E"],
        "happy": ["#5A6A1A", "#1A220A", "#FFE38A"],
        "aggressive": ["#7A1A20", "#22070A", "#FFB3A7"],
        "dark": ["#1A1F2A", "#07090D", "#D0D6E0"],
        "melancholic": ["#1F3558", "#0A1422", "#C7D7F2"],
        "sad": ["#1F3558", "#0A1422", "#C7D7F2"],
        "calm": ["#1F5A4A", "#0A1F1A", "#D7F2E8"],
        "romantic": ["#6A1F45", "#220A18", "#FFD1E6"],
        "dreamy": ["#3A3F7A", "#12142A", "#E0D9FF"],
        "neutral": ["#2A3550", "#0B1018", "#E6EDF7"],
    }
    return palettes.get(m, palettes["neutral"])


def _build_scenes(
    *,
    title: str,
    artist: str | None,
    duration_sec: float,
    lyrics: list[dict[str, Any]],
    promo: dict[str, Any] | None,
    beats: list[float] | None = None,
    sections: list[dict[str, Any]] | None = None,
) -> list[MotionScene]:
    scenes: list[MotionScene] = []
    safe_beats = [float(b) for b in (beats or []) if isinstance(b, (int, float)) and 0.0 <= float(b) <= duration_sec]
    safe_sections = sections or []

    # Title card
    title_end = min(4.0, max(2.0, duration_sec * 0.15))
    hook = (promo or {}).get("hook", "") if isinstance(promo, dict) else ""
    scenes.append(MotionScene(
        id="scene-title",
        template="title_card",
        start_sec=0.0,
        end_sec=round(title_end, 3),
        text=title,
        data={"artist": artist or "", "subtitle": hook},
    ))

    # Lower third / hook
    if hook and duration_sec > 6.0:
        scenes.append(MotionScene(
            id="scene-lower-third",
            template="lower_third",
            start_sec=round(min(title_end + 0.2, duration_sec - 1.0), 3),
            end_sec=round(min(title_end + 3.2, duration_sec - 0.2), 3),
            text=str(hook),
            data={"artist": artist or "", "label": "HOOK"},
        ))

    # Progress bar (full duration)
    if duration_sec > 0:
        scenes.append(MotionScene(
            id="scene-progress",
            template="progress_bar",
            start_sec=0.0,
            end_sec=round(duration_sec, 3),
            text=None,
            data={"sections": safe_sections[:24]},
        ))

    # Beat pulse overlay (subtle, uses beats in data)
    if safe_beats:
        scenes.append(MotionScene(
            id="scene-beat-pulse",
            template="beat_pulse",
            start_sec=0.0,
            end_sec=round(duration_sec, 3),
            text=None,
            data={"beats": safe_beats[:400]},
        ))

    # Lyric lines (parameterized; renderer decides styling)
    for i, line in enumerate(lyrics[:120]):
        start = float(line.get("start_sec", 0.0))
        end = float(line.get("end_sec", start + 1.0))
        if end <= start:
            end = start + 0.2
        if start >= duration_sec:
            break
        scenes.append(MotionScene(
            id=f"scene-lyric-{i+1}",
            template="lyric_line",
            start_sec=round(start, 3),
            end_sec=round(min(end, duration_sec), 3),
            text=str(line.get("text") or ""),
            data={"line_id": line.get("id")},
        ))

    # Outro
    if duration_sec > 3.0:
        outro_start = max(title_end, duration_sec - 2.5)
        scenes.append(MotionScene(
            id="scene-outro",
            template="outro_card",
            start_sec=round(outro_start, 3),
            end_sec=round(duration_sec, 3),
            text=title,
            data={"artist": artist or ""},
        ))

    # Ensure no zero-length scenes
    return [s for s in scenes if s.end_sec > s.start_sec]
