from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings


class LLMError(RuntimeError):
    pass


@dataclass(frozen=True)
class LLMResult:
    text: str
    provider: str
    model: str


def _ollama_chat(*, settings: Settings, system: str, user: str) -> LLMResult:
    url = settings.ollama_url.rstrip("/") + "/api/chat"
    payload = {
        "model": settings.llm_model,
        "stream": False,
        "format": "json",
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "options": {"temperature": 0.2},
    }
    try:
        response = httpx.post(url, json=payload, timeout=settings.llm_timeout_sec)
        response.raise_for_status()
        data = response.json()
    except Exception as exc:  # noqa: BLE001
        raise LLMError(f"Ollama request failed: {exc}") from exc
    message = (data.get("message") or {}).get("content")
    if not isinstance(message, str) or not message.strip():
        raise LLMError("Ollama returned empty response")
    return LLMResult(text=message.strip(), provider="ollama", model=settings.llm_model)


def generate_json(*, settings: Settings, system: str, user: str) -> LLMResult:
    provider = (settings.llm_provider or "none").strip().lower()
    if provider in {"", "none", "off", "disabled"}:
        raise LLMError("LLM provider is disabled")
    if provider == "ollama":
        return _ollama_chat(settings=settings, system=system, user=user)
    raise LLMError(f"Unsupported LLM provider: {provider}")


def parse_json_object(text: str) -> dict[str, Any]:
    raw = text.strip()
    # tolerate fenced blocks
    if raw.startswith("```"):
        lines = raw.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        # try to extract first object
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            try:
                payload = json.loads(raw[start : end + 1])
            except json.JSONDecodeError:
                raise LLMError(f"LLM returned invalid JSON: {exc}") from exc
        else:
            raise LLMError(f"LLM returned invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise LLMError("LLM JSON must be an object")
    return payload
