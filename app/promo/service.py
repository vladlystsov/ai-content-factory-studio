from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field
from sqlalchemy.orm import Session

from app.config import Settings
from app.contracts import (
    ACFModel,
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
from app.llm.client import LLMResult, generate_json, parse_json_object
from app.projects.service import ProjectService, SyncOutcome
from app.promo.errors import PromoNotFound
from app.tracks.service import TrackService

_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_HASHTAG_RE = re.compile(r"(?<!\w)#[^\s#]+")
_MOMENT_SECTIONS = ("intro", "verse", "pre-chorus", "chorus", "drop", "bridge", "outro", "unknown")

_SYSTEM_RU = (
    "Ты — часть AI Content Factory Studio. Отвечай ТОЛЬКО валидным JSON-объектом, "
    "без markdown-обёрток и пояснений. Пиши тексты на русском языке, если лирика или "
    "название трека на русском; иначе — на языке лирики. Не выдумывай факты, тайминги, "
    "BPM, секции и строки, которых нет во входных данных."
)
_SYSTEM_RU_FORCE = (
    "Ты — часть AI Content Factory Studio. Отвечай ТОЛЬКО валидным JSON-объектом, "
    "без markdown-обёрток и пояснений. Всегда пиши тексты на русском языке, даже если "
    "лирика на другом языке. Не выдумывай факты, тайминги, BPM, секции и строки, "
    "которых нет во входных данных."
)
_SYSTEM_EN = (
    "You are part of AI Content Factory Studio. Reply with a single valid JSON object ONLY, "
    "without markdown fences or explanations. Always write copy in English, even if the "
    "lyrics are in another language. Never invent facts, timings, BPM, sections or lines "
    "that are not in the input data."
)


def _system_prompt(settings: Settings) -> str:
    language = (settings.content_language or "auto").strip().lower()
    if language == "en":
        return _SYSTEM_EN
    if language == "ru":
        return _SYSTEM_RU_FORCE
    return _SYSTEM_RU


@dataclass
class PromoBundle:
    plan: PromoPlan
    path: str
    manifest: ProjectManifest
    sync: SyncOutcome | None = None
    meta: dict[str, Any] | None = None


@dataclass
class _SkillCall:
    value: dict[str, Any] | None
    source: str
    provider: str | None
    model: str | None
    attempts: int
    error: str | None = None


class _MomentSkillOutput(ACFModel):
    section: Literal["intro", "verse", "pre-chorus", "chorus", "drop", "bridge", "outro", "unknown"]
    mood: str = Field(min_length=1, max_length=60)
    mood_tags: list[Annotated[str, Field(min_length=1, max_length=30)]] = Field(
        min_length=1, max_length=6
    )
    energy: float = Field(ge=0, le=1)
    hook_line: str = Field(min_length=1)
    why: str = Field(min_length=1, max_length=400)
    confidence: float = Field(ge=0, le=1)


class _ProducerSkillOutput(ACFModel):
    video_hook: str = Field(min_length=1, max_length=80)
    post_caption: str = Field(min_length=20, max_length=1200)
    filming_idea: str = Field(min_length=10, max_length=400)
    promo_strategy: list[Annotated[str, Field(min_length=5, max_length=200)]] = Field(
        min_length=3, max_length=3
    )


class _CriticIssue(ACFModel):
    field: str = Field(min_length=1)
    severity: Literal["block", "warn"]
    message: str = Field(min_length=1, max_length=300)


class _CriticSkillOutput(ACFModel):
    verdict: Literal["pass", "fail"]
    score: float = Field(ge=0, le=1)
    issues: list[_CriticIssue] = Field(default_factory=list)
    rewrite_hint: str = Field(default="", max_length=500)


def promo_rel_path(track_id: str) -> str:
    return f"tracks/{track_id}/promo_plan.json"


def promo_meta_rel_path(track_id: str) -> str:
    return f"tracks/{track_id}/promo_meta.json"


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


def _load_json_dict(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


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
    curve = analysis.energy.curve if analysis.energy is not None else []

    def _score(section: Any) -> tuple[int, float, float, float]:
        points = [p.v for p in curve if section.start <= p.t <= section.end]
        energy = sum(points) / len(points) if points else 0.0
        label = (section.label or "").strip().lower()
        preferred = 1 if label in {"chorus", "drop"} else 0
        return (preferred, energy, float(section.confidence), -float(section.start))

    best = max(analysis.sections, key=_score)
    return best.label or "chorus"


def _energy(analysis: TrackAnalysis | None) -> float:
    if analysis is None or analysis.energy is None:
        return 0.7
    return max(0.0, min(1.0, float(analysis.energy.mean)))


def _mood(track: Track, analysis: TrackAnalysis | None) -> str:
    if track.mood:
        return track.mood
    if analysis is not None and analysis.mood is not None and analysis.mood.label:
        return analysis.mood.label
    return "energetic"


def _genre(track: Track, analysis: TrackAnalysis | None) -> str:
    if track.genre:
        return track.genre
    if analysis is not None and analysis.genre is not None and analysis.genre.label:
        return analysis.genre.label
    return "music"


def _screen_hook(hook: str) -> str:
    text = _EMOJI_RE.sub("", hook.replace("#", " ")).strip()
    words = text.split()
    if len(words) > 8:
        text = " ".join(words[:8]).rstrip(",.;:—-")
    return text or "Слушай до конца"


def _lyrics_fragment_lines(
    lyrics: LyricsDocument | None,
    edl: EditDecisionList | None,
    hook: str,
) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    if lyrics is not None:
        start = edl.fragment.start if edl is not None else 0.0
        end = edl.fragment.end if edl is not None else None
        for line in lyrics.lines:
            text = line.text.strip()
            if not text:
                continue
            line_start = line.start_ms / 1000.0
            line_end = line.end_ms / 1000.0
            if end is not None and (line_end < start or line_start > end):
                continue
            lines.append({"text": text, "start": round(line_start, 2), "end": round(line_end, 2)})
    if not any(item["text"] == hook for item in lines):
        lines.append({"text": hook})
    return lines[:16]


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
    from app.paths import bundle_root

    return bundle_root() / "skills"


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


def _normalize_moment_output(
    raw: dict[str, Any], *, fallback_hook: str, energy: float, allowed_hooks: list[str]
) -> dict[str, Any]:
    data = dict(raw)
    hook = data.get("hook_line")
    hook_text = hook.strip() if isinstance(hook, str) else ""
    data["hook_line"] = hook_text if hook_text and hook_text in allowed_hooks else fallback_hook
    # Deterministic pipeline owns energy; the model only describes the moment.
    data["energy"] = energy
    return _MomentSkillOutput.model_validate(data).model_dump(mode="json")


def _normalize_producer_output(raw: dict[str, Any]) -> dict[str, Any]:
    data = dict(raw)
    for key in ("video_hook", "post_caption", "filming_idea"):
        value = data.get(key)
        if isinstance(value, str):
            data[key] = value.strip()
    hook = data.get("video_hook")
    if isinstance(hook, str):
        data["video_hook"] = hook.strip('"\'«»“”')
    strategy = data.get("promo_strategy")
    if isinstance(strategy, list):
        data["promo_strategy"] = [
            item.strip() if isinstance(item, str) else item for item in strategy
        ]
    return _ProducerSkillOutput.model_validate(data).model_dump(mode="json")


def _normalize_critic_output(raw: dict[str, Any]) -> dict[str, Any]:
    data = dict(raw)
    if data.get("rewrite_hint") is None:
        data["rewrite_hint"] = ""
    return _CriticSkillOutput.model_validate(data).model_dump(mode="json")


def _rule_issues(plan: PromoPlan) -> list[str]:
    issues: list[str] = []
    hook = plan.video_hook.strip()
    if len(hook.split()) > 8:
        issues.append("video_hook длиннее 8 слов")
    if "#" in hook:
        issues.append("video_hook содержит хэштег")
    if _EMOJI_RE.search(hook):
        issues.append("video_hook содержит эмодзи")
    caption = plan.post_caption.strip()
    tags = _HASHTAG_RE.findall(caption)
    if not 5 <= len(tags) <= 7:
        issues.append(f"post_caption: нужно 5–7 хэштегов, сейчас {len(tags)}")
    else:
        tail = caption.splitlines()[-1].split() if caption else []
        if not tail or not all(token.startswith("#") for token in tail) or len(tail) != len(tags):
            issues.append("post_caption: хэштеги должны идти в конце отдельной строкой")
    if len(plan.promo_strategy) != 3:
        issues.append("promo_strategy: должно быть ровно 3 шага")
    if not plan.filming_idea.strip():
        issues.append("filming_idea пустой")
    return issues


def _skill_record(call: _SkillCall) -> dict[str, Any]:
    record: dict[str, Any] = {
        "source": call.source,
        "provider": call.provider,
        "model": call.model,
        "attempts": call.attempts,
    }
    if call.error:
        record["error"] = call.error
    return record


def _call_skill(
    *,
    settings: Settings,
    skill_name: str,
    payload: dict[str, Any],
    normalize: Callable[[dict[str, Any]], dict[str, Any]],
    extra_system: str = "",
    attempts: int = 2,
) -> _SkillCall:
    skill = _load_skill(skill_name)
    system_parts = [
        _system_prompt(settings),
        f"Skill: {skill_name}",
        f"Instructions:\n{skill.get('instructions', '')}",
    ]
    schema = skill.get("schema")
    if schema:
        system_parts.append("JSON schema:\n" + json.dumps(schema, ensure_ascii=False))
    examples = skill.get("examples")
    if examples:
        system_parts.append(
            "Examples (input/output):\n" + json.dumps(examples, ensure_ascii=False)[:1800]
        )
    if extra_system:
        system_parts.append("Дополнительные требования:\n" + extra_system)
    system = "\n\n".join(system_parts)
    base_user = json.dumps(payload, ensure_ascii=False)
    prompt = base_user
    max_attempts = max(1, attempts)
    last_error: str | None = None
    last_provider: str | None = (settings.llm_provider or "none").strip().lower() or None
    last_model: str | None = settings.llm_model or None
    for attempt in range(1, max_attempts + 1):
        try:
            result: LLMResult = generate_json(settings=settings, system=system, user=prompt)
            last_provider = result.provider
            last_model = result.model
            raw = parse_json_object(result.text)
            value = normalize(raw)
            return _SkillCall(
                value=value,
                source="ollama",
                provider=result.provider,
                model=result.model,
                attempts=attempt,
            )
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)[:400]
            prompt = (
                base_user
                + "\n\nПредыдущий ответ не прошёл проверку: "
                + last_error
                + "\nВерни только валидный JSON-объект строго по схеме."
            )
    return _SkillCall(
        value=None,
        source="error",
        provider=last_provider,
        model=last_model,
        attempts=max_attempts,
        error=last_error,
    )


def _build_meta(
    *,
    track: Track,
    platform: str,
    source: str,
    provider: str,
    model: str | None,
    skills: dict[str, Any],
    plan: PromoPlan,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "track_id": track.id,
        "platform": platform,
        "source": source,
        "provider": provider,
        "model": model,
        "skills": skills,
        "validation": plan.validation.model_dump(mode="json", by_alias=True),
        "created_at": datetime.now(UTC).isoformat(),
    }


def _deterministic_plan(
    *,
    track: Track,
    hook: str,
    mood: str,
    genre: str,
    energy: float,
    section: str,
    platform: str,
) -> PromoPlan:
    screen_hook = _screen_hook(hook)
    plan = PromoPlan(
        track_id=track.id,
        video_hook=screen_hook,
        post_caption=_caption(track, screen_hook, mood, genre),
        filming_idea=(
            f"Сними крупный план под первый хук «{screen_hook}» в ритме секции {section}, "
            "добавь движение камеры и смену кадра на припев."
        ),
        promo_strategy=_platform_strategy(platform),
        moment_analysis=MomentAnalysis(section=section, mood=mood, energy=energy, hook_line=hook),
        validation=PromoValidation(schema="pass", rules="pass", critic="pass"),
    )
    if _rule_issues(plan):
        plan = plan.model_copy(
            update={"validation": PromoValidation(schema="pass", rules="fail", critic="fail")}
        )
    return plan


def _plan_from_producer(
    track_id: str, value: dict[str, Any], moment: MomentAnalysis
) -> PromoPlan:
    return PromoPlan(
        track_id=track_id,
        video_hook=value["video_hook"],
        post_caption=value["post_caption"],
        filming_idea=value["filming_idea"],
        promo_strategy=list(value["promo_strategy"]),
        moment_analysis=moment,
        validation=PromoValidation(schema="pass", rules="pass", critic="pass"),
    )


def _generate_promo_plan(
    *,
    settings: Settings,
    track: Track,
    lyrics: LyricsDocument | None,
    edl: EditDecisionList | None,
    analysis: TrackAnalysis | None,
    platform: str,
) -> tuple[PromoPlan, dict[str, Any]]:
    hook = _pick_hook(track, lyrics, edl)
    section = _pick_section(analysis)
    energy = _energy(analysis)
    mood = _mood(track, analysis)
    genre = _genre(track, analysis)
    deterministic = _deterministic_plan(
        track=track,
        hook=hook,
        mood=mood,
        genre=genre,
        energy=energy,
        section=section,
        platform=platform,
    )
    llm_provider = (settings.llm_provider or "none").strip().lower()
    if llm_provider in {"", "none", "off", "disabled"}:
        meta = _build_meta(
            track=track,
            platform=platform,
            source="deterministic",
            provider="deterministic",
            model=None,
            skills={},
            plan=deterministic,
        )
        return deterministic, meta

    lyrics_fragment = _lyrics_fragment_lines(lyrics, edl, hook)
    allowed_hooks = [str(item["text"]) for item in lyrics_fragment]
    fragment_start = edl.fragment.start if edl is not None else 0.0
    fragment_end = edl.fragment.end if edl is not None else float(track.duration_sec or 0.0)
    cuts_count = len(edl.video_tracks[0].segments) if edl is not None and edl.video_tracks else 0
    beats_count = len(analysis.beat_times) if analysis is not None else 0
    bpm = analysis.bpm if analysis is not None else track.bpm
    key_note = (
        f"{analysis.key.note} {analysis.key.mode}"
        if analysis is not None and analysis.key is not None
        else None
    )
    track_payload = {
        "id": track.id,
        "title": track.title,
        "artist": track.artist,
        "genre": genre,
        "mood": mood,
        "bpm": bpm,
        "key": key_note,
        "duration_sec": track.duration_sec,
        "content_language": settings.content_language,
    }
    base_moment = MomentAnalysis(section=section, mood=mood, energy=energy, hook_line=hook)
    skills_meta: dict[str, Any] = {}

    # Step 1: moment_analyst. On failure we continue with deterministic moment context.
    moment_call = _call_skill(
        settings=settings,
        skill_name="moment_analyst",
        payload={
            "track": track_payload,
            "fragment": {
                "start": round(float(fragment_start), 2),
                "end": round(float(fragment_end), 2),
                "section": section,
                "energy": energy,
            },
            "lyrics_fragment": lyrics_fragment,
            "beat_grid_summary": {"cuts": cuts_count, "beats": beats_count},
        },
        normalize=lambda raw: _normalize_moment_output(
            raw, fallback_hook=hook, energy=energy, allowed_hooks=allowed_hooks
        ),
        extra_system=(
            "Верни section из списка: "
            + ", ".join(_MOMENT_SECTIONS)
            + ". hook_line должен дословно совпадать с одной из строк lyrics_fragment; "
            "energy равно переданному значению."
        ),
    )
    skills_meta["moment_analyst"] = _skill_record(moment_call)
    if moment_call.value is not None:
        moment_value = moment_call.value
        moment = MomentAnalysis(
            section=moment_value["section"],
            mood=moment_value["mood"],
            energy=float(moment_value["energy"]),
            hook_line=moment_value["hook_line"],
        )
        moment_context: dict[str, Any] = {
            "section": moment_value["section"],
            "mood": moment_value["mood"],
            "energy": float(moment_value["energy"]),
            "hook_line": moment_value["hook_line"],
            "mood_tags": moment_value["mood_tags"],
            "why": moment_value["why"],
            "confidence": moment_value["confidence"],
        }
    else:
        moment = base_moment
        moment_context = {
            "section": section,
            "mood": mood,
            "energy": energy,
            "hook_line": hook,
            "mood_tags": [mood] if mood else ["music"],
            "why": "",
            "confidence": 0.0,
            "source": "deterministic",
        }

    producer_payload = {
        "track": track_payload,
        "moment_analysis": moment_context,
        "lyrics_fragment": lyrics_fragment,
        "platform": platform,
    }
    candidate: PromoPlan | None = None
    hint = ""
    for revision in range(2):
        producer_call = _call_skill(
            settings=settings,
            skill_name="promo_producer",
            payload=producer_payload,
            normalize=_normalize_producer_output,
            extra_system=hint,
            attempts=2 if revision == 0 else 1,
        )
        producer_record = _skill_record(producer_call)
        if revision > 0:
            producer_record["revisions"] = 1
        skills_meta["promo_producer"] = producer_record
        if producer_call.value is None:
            break
        draft = _plan_from_producer(track.id, producer_call.value, moment)
        issues = _rule_issues(draft)
        if issues:
            hint = (
                "Исправь нарушения правил: "
                + "; ".join(issues)
                + ". video_hook ≤ 8 слов без хэштегов и эмодзи; post_caption из 2–4 фраз "
                "с 5–7 хэштегами в конце; ровно 3 конкретных шага стратегии."
            )
            continue
        critic_call = _call_skill(
            settings=settings,
            skill_name="plan_critic",
            payload={
                "plan": draft.model_dump(mode="json", by_alias=True),
                "lyrics_fragment": lyrics_fragment,
                "category": "beats",
                "platform": platform,
            },
            normalize=_normalize_critic_output,
            attempts=2 if revision == 0 else 1,
        )
        critic_record = _skill_record(critic_call)
        if revision > 0:
            critic_record["revisions"] = 1
        skills_meta["plan_critic"] = critic_record
        if critic_call.value is None:
            break
        critic = critic_call.value
        block_issues = [
            issue for issue in critic.get("issues", []) if issue.get("severity") == "block"
        ]
        if critic.get("verdict") == "pass" or not block_issues:
            candidate = draft.model_copy(
                update={"validation": PromoValidation(schema="pass", rules="pass", critic="pass")}
            )
            break
        parts = [str(critic.get("rewrite_hint") or "").strip()]
        parts.extend(f"{issue['field']}: {issue['message']}" for issue in block_issues)
        hint = (
            "Замечания критика (обязательно исправь): "
            + "; ".join(part for part in parts if part)
            + ". Сохрани структуру и верни только JSON."
        )

    if candidate is not None:
        producer_meta = skills_meta.get("promo_producer", {})
        meta = _build_meta(
            track=track,
            platform=platform,
            source="ollama",
            provider=str(producer_meta.get("provider") or llm_provider),
            model=str(producer_meta.get("model") or settings.llm_model or ""),
            skills=skills_meta,
            plan=candidate,
        )
        return candidate, meta

    meta = _build_meta(
        track=track,
        platform=platform,
        source="deterministic",
        provider="deterministic",
        model=None,
        skills=skills_meta,
        plan=deterministic,
    )
    return deterministic, meta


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
        meta = _load_json_dict(project_dir / promo_meta_rel_path(track.id))
        return PromoBundle(
            plan=plan,
            path=promo_rel_path(track.id),
            manifest=manifest,
            meta=meta,
        )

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

        plan, meta = _generate_promo_plan(
            settings=self.settings,
            track=track,
            lyrics=lyrics,
            edl=edl,
            analysis=analysis,
            platform=platform,
        )

        out_path = project_dir / promo_rel_path(track.id)
        _atomic_write_text(out_path, plan.model_dump_json(indent=2) + "\n")
        meta_path = project_dir / promo_meta_rel_path(track.id)
        _atomic_write_text(
            meta_path,
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        )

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
        return PromoBundle(
            plan=plan,
            path=promo_rel_path(track.id),
            manifest=manifest,
            sync=outcome,
            meta=meta,
        )
