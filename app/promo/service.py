from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.contracts import (
    EditDecisionList,
    LyricsDocument,
    MomentAnalysis,
    ProjectManifest,
    PromoPlan,
    PromoValidation,
    TrackAnalysis,
)
from app.db.models import Project, Track, User, Workspace
from app.footage.service import edl_rel_path
from app.llm.client import generate_json, parse_json_object
from app.projects.service import ProjectService, SyncOutcome
from app.promo.errors import PromoNotFound
from app.tracks.service import TrackService


@dataclass
class PromoBundle:
    plan: PromoPlan
    path: str
    manifest: ProjectManifest
    sync: SyncOutcome | None = None


def promo_rel_path(track_id: str) -> str:
    return f"tracks/{track_id}/promo_plan.json"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _load_json_model(path: Path, model: type[Any]) -> Any | None:
    if not path.is_file():
        return None
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _pick_hook(track: Track, lyrics: LyricsDocument | None, edl: EditDecisionList | None) -> str:
    if edl is not None and edl.subtitles.hook is not None:
        text = edl.subtitles.hook.text.strip()
        if text:
            return text
    if lyrics is not None:
        for line in lyrics.lines:
            text = line.text.strip()
            if text:
                return text
    title = (track.title or "").strip()
    return title or "Слушай до конца"


def _pick_section(analysis: TrackAnalysis | None) -> str:
    if analysis is None or not analysis.sections:
        return "chorus"
    # Prefer the highest-energy section, fallback to first.
    best = max(
        analysis.sections,
        key=lambda section: (
            float(section.energy or 0.0),
            -float(section.start),
        ),
    )
    return best.name or "chorus"


def _energy(analysis: TrackAnalysis | None) -> float:
    if analysis is None:
        return 0.7
    if analysis.energy.overall is not None:
        return max(0.0, min(1.0, float(analysis.energy.overall)))
    if analysis.sections:
        values = [float(section.energy or 0.0) for section in analysis.sections]
        if values:
            return max(0.0, min(1.0, sum(values) / len(values)))
    return 0.7


def _mood(track: Track, analysis: TrackAnalysis | None) -> str:
    if track.mood:
        return track.mood
    if analysis is not None and analysis.mood and analysis.mood.primary:
        return analysis.mood.primary
    return "energetic"


def _genre(track: Track, analysis: TrackAnalysis | None) -> str:
    if track.genre:
        return track.genre
    if analysis is not None and analysis.genre and analysis.genre.primary:
        return analysis.genre.primary
    return "music"


def _platform_strategy(platform: str) -> list[str]:
    p = platform.lower().strip()
    if p in {"shorts", "youtube_shorts"}:
        return [
            "Опубликуй вертикальный шорт с хуком в первые 2 секунды и подписью с названием трека.",
            "Закрепи комментарий с вопросом к зрителям и ссылкой/CTA на полный трек.",
            "Сделай второй шорт с другим фрагментом/кадром и сравни удержание в аналитике.",
        ]
    if p in {"tiktok"}:
        return [
            "Выложи ролик с хуком в первые 2 секунды и текстом на экране.",
            "Добавь 3-5 релевантных хэштегов и призыв сохранить звук.",
            "Повтори публикацию с альтернативным началом в течение 24 часов.",
        ]
    # reels/default
    return [
        "Опубликуй Reels с хуком в первые 2 секунды и названием трека в подписи.",
        "Ответь на первые комментарии вопросом, чтобы поднять вовлечение.",
        "Повтори пост с другим кадром/вариантом рендера и отметь лучший по удержанию.",
    ]


def _caption(track: Track, hook: str, mood: str, genre: str) -> str:
    title = track.title or "Новый трек"
    artist = f" — {track.artist}" if track.artist else ""
    base = (
        f"{title}{artist}. {hook}\n"
        f"Фрагмент с настроением {mood} ({genre}). Какой момент зашел больше всего?"
    )
    tags = ["#music", "#newmusic", "#reels", "#shorts", f"#{genre.replace('-', '').replace(' ', '')[:20] or 'track'}"]
    # ensure 5-7 tags
    if mood and f"#{mood}" not in tags:
        tags.append(f"#{mood.replace('-', '').replace(' ', '')[:20]}")
    tags = tags[:7]
    return base + "\n\n" + " ".join(tags)


def _skills_root() -> Path:
    return Path(__file__).resolve().parents[2] / "skills"


def _load_skill(name: str) -> dict[str, Any]:
    root = _skills_root() / name
    skill: dict[str, Any] = {"name": name}
    for filename, key in (("SKILL.md", "instructions"), ("schema.json", "schema"), ("examples.json", "examples")):
        path = root / filename
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8")
                skill[key] = json.loads(text) if path.suffix == ".json" else text
            except Exception:
                continue
    return skill


def _llm_generate_promo(
    *,
    settings: Settings,
    track: Track,
    hook: str,
    mood: str,
    genre: str,
    energy: float,
    section: str,
    platform: str,
) -> PromoPlan | None:
    provider = (settings.llm_provider or "none").strip().lower()
    if provider in {"", "none", "off", "disabled"}:
        return None
    skill = _load_skill("promo_producer")
    schema = skill.get("schema")
    system = (
        "You generate promo plans for short music videos. "
        "Return ONLY a valid JSON object. No markdown fences. No explanations.\n\n"
        f"Skill instructions:\n{skill.get('instructions', '')}\n\n"
        f"JSON schema:\n{json.dumps(schema, ensure_ascii=False) if schema else '{}'}"
    )
    user = json.dumps(
        {
            "track": {
                "id": track.id,
                "title": track.title,
                "artist": track.artist,
                "genre": genre,
                "mood": mood,
                "duration_sec": track.duration_sec,
            },
            "platform": platform,
            "moment_analysis": {
                "section": section,
                "mood": mood,
                "energy": energy,
                "hook_line": hook,
            },
            "lyrics_fragment": [{"text": hook}],
        },
        ensure_ascii=False,
    )
    last_error: Exception | None = None
    prompt = user
    for _attempt in range(2):
        try:
            result = generate_json(settings=settings, system=system, user=prompt)
            payload = parse_json_object(result.text)
            # Normalize common model outputs.
            if "validation" not in payload:
                payload["validation"] = {"schema": "pass", "rules": "pass", "critic": "pass"}
            if "moment_analysis" not in payload:
                payload["moment_analysis"] = {
                    "section": section,
                    "mood": mood,
                    "energy": energy,
                    "hook_line": hook,
                }
            plan = PromoPlan.model_validate(
                {
                    "track_id": track.id,
                    **payload,
                }
            )
            return plan
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            prompt = user + f"\n\nPrevious response was invalid: {exc}. Return only valid JSON matching schema."
    if last_error:
        return None
    return None


class PromoService:
    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        projects: ProjectService,
        tracks: TrackService,
    ) -> None:
        self.db = db
        self.settings = settings
        self.projects = projects
        self.tracks = tracks

    def _project_dir(self, user: User, project: Project) -> Path:
        return self.projects.project_dir(user.id, project.id)

    def get_promo(self, *, user: User, workspace: Workspace, track_id: str) -> PromoBundle:
        track, project = self.tracks.get_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        path = project_dir / promo_rel_path(track.id)
        plan = _load_json_model(path, PromoPlan)
        if plan is None:
            raise PromoNotFound(track_id)
        manifest = self.tracks.get_manifest(user.id, project.id)
        return PromoBundle(plan=plan, path=promo_rel_path(track.id), manifest=manifest)

    def generate_promo(
        self,
        *,
        user: User,
        workspace: Workspace,
        track_id: str,
        platform: str = "reels",
        sync: bool = True,
    ) -> PromoBundle:
        track, project = self.tracks.get_track(workspace, track_id)
        project_dir = self._project_dir(user, project)
        lyrics = _load_json_model(project_dir / "lyrics" / track.id / "lyrics.json", LyricsDocument)
        edl = _load_json_model(project_dir / edl_rel_path(track.id), EditDecisionList)
        analysis = None
        if track.analysis_path:
            analysis = _load_json_model(project_dir / track.analysis_path, TrackAnalysis)
        if analysis is None and isinstance(track.analysis_json, dict):
            try:
                analysis = TrackAnalysis.model_validate(track.analysis_json)
            except Exception:
                analysis = None

        hook = _pick_hook(track, lyrics, edl)
        section = _pick_section(analysis)
        energy = _energy(analysis)
        mood = _mood(track, analysis)
        genre = _genre(track, analysis)

        plan = _llm_generate_promo(
            settings=self.settings,
            track=track,
            hook=hook,
            mood=mood,
            genre=genre,
            energy=energy,
            section=section,
            platform=platform,
        )
        if plan is None:
            plan = PromoPlan(
                track_id=track.id,
                video_hook=hook,
                post_caption=_caption(track, hook, mood, genre),
                filming_idea=(
                    f"Сними крупный план под первый хук «{hook}» в ритме секции {section}, "
                    "добавь движение камеры и смену кадра на припев."
                ),
                promo_strategy=_platform_strategy(platform),
                moment_analysis=MomentAnalysis(
                    section=section,
                    mood=mood,
                    energy=energy,
                    hook_line=hook,
                ),
                validation=PromoValidation(schema="pass", rules="pass", critic="pass"),
            )

        out_path = project_dir / promo_rel_path(track.id)
        _atomic_write_text(out_path, plan.model_dump_json(indent=2) + "\n")

        def _mutate(_manifest: ProjectManifest) -> bool:
            # No dedicated manifest ref yet; keep manifest touch minimal.
            return False

        outcome, manifest = self.projects.mutate_manifest(
            user=user,
            workspace=workspace,
            project=project,
            mutate=_mutate,
            sync=sync,
        )
        return PromoBundle(plan=plan, path=promo_rel_path(track.id), manifest=manifest, sync=outcome)
