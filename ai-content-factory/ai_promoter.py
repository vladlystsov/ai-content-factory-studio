from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Optional

import requests

from config import Settings, TrackCategory

logger = logging.getLogger(__name__)


@dataclass
class PromoPlan:
    video_hook: str
    post_caption: str
    filming_idea: str
    promo_strategy: list[str]
    raw_response: dict[str, Any]


class LLMError(RuntimeError):
    pass


def generate_promo_plan(
    *,
    settings: Settings,
    category: TrackCategory,
    track_name: str,
    bpm: float,
    key_note: str,
    key_mode: str,
    transcript_text: str,
) -> PromoPlan:
    """Generate promo plan using configured LLM provider."""
    system_prompt = _build_system_prompt()
    user_prompt = _build_user_prompt(
        category=category,
        track_name=track_name,
        bpm=bpm,
        key_note=key_note,
        key_mode=key_mode,
        transcript_text=transcript_text,
    )

    provider = settings.llm_provider.lower().strip()
    if provider == "ollama":
        raw = _call_ollama(settings, system_prompt, user_prompt)
    elif provider == "groq":
        raw = _call_groq(settings, system_prompt, user_prompt)
    else:
        raise LLMError(f"Unsupported LLM_PROVIDER: {settings.llm_provider}")

    plan = _parse_plan(raw)
    return plan


def _build_system_prompt() -> str:
    return (
        "Ты — музыкальный A&R-менеджер и SMM-продюсер, который специализируется на "
        "продвижении независимых артистов в вертикальных видео (Reels / Shorts / TikTok). "
        "Ты понимаешь, как цеплять внимание с первых секунд, как писать короткие хуки и "
        "как давать практичные шаги продвижения без воды.\n\n"
        "Отвечай СТРОГО валидным JSON-объектом без markdown, без пояснений вокруг. "
        "Все текстовые значения должны быть на русском языке."
    )


def _build_user_prompt(
    *,
    category: TrackCategory,
    track_name: str,
    bpm: float,
    key_note: str,
    key_mode: str,
    transcript_text: str,
) -> str:
    category_map = {
        TrackCategory.BEATS: "01_Beats (чистый бит / инструментал)",
        TrackCategory.FIRST_VOCAL: "02_First_Vocal (демка с сырым вокалом / первый дубль / фристайл)",
        TrackCategory.RELEASES: "03_Releases (готовый сведенный и отмастеренный трек)",
    }
    cat_label = category_map.get(category, category.value)

    hook_guidance = {
        TrackCategory.BEATS: (
            "Хук должен провоцировать фит/коллаб или комментарии (например: "
            "\"Кто бы залетел на этот бит?\", \"Какой артист сюда просится?\" и т.п.)."
        ),
        TrackCategory.FIRST_VOCAL: (
            "Хук должен создавать эффект сторителлинга/закулисья (например: "
            "\"Записал это за 10 минут\", \"Первый дубль, даже не правил\" и т.п.)."
        ),
        TrackCategory.RELEASES: (
            "Хук должен давать эмоциональный триггер и попадать в чувство слушателя "
            "(например: \"Когда отпустил, но всё ещё помнишь\" и т.п.)."
        ),
    }

    transcript_block = transcript_text.strip() if transcript_text.strip() else "(текста нет / инструментал)"

    return f"""
Сгенерируй контент-план для короткого промо-ролика.

Данные трека:
- Категория: {cat_label}
- Название файла: {track_name}
- BPM: {bpm:.1f}
- Тональность/характер: {key_note} {key_mode}
- Распознанный текст фрагмента (если есть): {transcript_block}

Требования к ответу (строго JSON):
{{
  "video_hook": "Короткая цепляющая фраза до 6-8 слов для первых 3 секунд видео. {hook_guidance.get(category, '')}",
  "post_caption": "Готовый текст поста для Reels/Shorts/TikTok: 1-2 коротких абзаца, вопрос-триггер для комментариев и 5-7 релевантных хэштегов в конце.",
  "filming_idea": "Конкретная идея, какое короткое видео (10 сек) артисту стоит доснять завтра под этот трек (локация, действие, ракурс).",
  "promo_strategy": [
    "Шаг 1 (конкретно для этого материала)",
    "Шаг 2 (конкретно для этого материала)",
    "Шаг 3 (конкретно для этого материала)"
  ]
}}

Важно:
- video_hook максимум 8 слов, без кавычек внутри, без эмодзи-перегруза.
- post_caption должен быть готов к копированию.
- promo_strategy должен учитывать категорию материала (бит/демка/релиз) и давать практичные действия (сниппет, таргет, посев, серия постов, доработка и т.д.).
""".strip()


def _call_ollama(settings: Settings, system_prompt: str, user_prompt: str) -> dict[str, Any]:
    url = settings.ollama_base_url.rstrip("/") + "/api/chat"
    payload = {
        "model": settings.ollama_model,
        "stream": False,
        "format": "json",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "options": {
            "temperature": 0.7,
        },
    }
    logger.info("Calling Ollama model=%s url=%s", settings.ollama_model, url)
    try:
        resp = requests.post(url, json=payload, timeout=180)
        resp.raise_for_status()
    except requests.RequestException as e:
        raise LLMError(f"Ollama request failed: {e}") from e

    data = resp.json()
    content = (
        data.get("message", {}).get("content")
        or data.get("response")
        or ""
    )
    if not content:
        raise LLMError(f"Ollama returned empty content: {data!r}")
    return _extract_json(content)


def _call_groq(settings: Settings, system_prompt: str, user_prompt: str) -> dict[str, Any]:
    if not settings.groq_api_key:
        raise LLMError("GROQ_API_KEY is not set but LLM_PROVIDER=groq")

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.groq_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.groq_model,
        "temperature": 0.7,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    logger.info("Calling Groq model=%s", settings.groq_model)
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=120)
        resp.raise_for_status()
    except requests.RequestException as e:
        # Include response body for easier debugging (without leaking key)
        detail = ""
        if isinstance(e, requests.HTTPError) and e.response is not None:
            detail = f" | body={e.response.text[:500]}"
        raise LLMError(f"Groq request failed: {e}{detail}") from e

    data = resp.json()
    try:
        content = data["choices"][0]["message"]["content"]
    except Exception as e:
        raise LLMError(f"Unexpected Groq response shape: {data!r}") from e
    if not content:
        raise LLMError("Groq returned empty content")
    return _extract_json(content)


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    # Strip markdown fences if present
    if text.startswith("```"):
        lines = text.splitlines()
        # drop first fence line
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    # Try direct parse
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass

    # Try to find JSON object boundaries
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        snippet = text[start : end + 1]
        try:
            obj = json.loads(snippet)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass

    raise LLMError(f"Failed to parse JSON from LLM response: {text[:500]}")


def _parse_plan(raw: dict[str, Any]) -> PromoPlan:
    def _as_str(key: str, default: str = "") -> str:
        val = raw.get(key, default)
        if val is None:
            return default
        if isinstance(val, (list, dict)):
            return json.dumps(val, ensure_ascii=False)
        return str(val).strip()

    video_hook = _as_str("video_hook")
    post_caption = _as_str("post_caption")
    filming_idea = _as_str("filming_idea")

    promo_strategy_raw = raw.get("promo_strategy", [])
    promo_strategy: list[str] = []
    if isinstance(promo_strategy_raw, list):
        promo_strategy = [str(x).strip() for x in promo_strategy_raw if str(x).strip()]
    elif isinstance(promo_strategy_raw, str) and promo_strategy_raw.strip():
        # Split by lines or numbered items
        for line in promo_strategy_raw.replace("\r", "\n").split("\n"):
            line = line.strip().lstrip("-•0123456789. )")
            if line:
                promo_strategy.append(line.strip())

    # Apply sensible defaults if model missed fields
    if not video_hook:
        video_hook = "Послушай этот трек до конца"
    if not post_caption:
        post_caption = "Новый звук уже здесь. Как вам? Напишите в комментариях.\n\n#music #newmusic #artist #reels #shorts"
    if not filming_idea:
        filming_idea = "Сними 10-секундное видео в студии/за ноутбуком с реакцией на этот фрагмент, крупный план + движение камеры."
    if not promo_strategy:
        promo_strategy = [
            "Выложи сниппет как Reels/Shorts с этим хуком и закрепи комментарий с вопросом.",
            "Сделай 2 альтернативные версии с другим первым кадром и протестируй, какая лучше держит retention.",
            "Разошли ролик в личные чаты/сообщества с просьбой честного фидбэка и сохрани лучшие реакции.",
        ]

    return PromoPlan(
        video_hook=video_hook,
        post_caption=post_caption,
        filming_idea=filming_idea,
        promo_strategy=promo_strategy[:5],
        raw_response=raw,
    )
