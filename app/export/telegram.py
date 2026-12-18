from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings
from app.render.errors import RenderValidationError


@dataclass(frozen=True)
class TelegramSendResult:
    ok: bool
    chat_id: str
    message_id: int | None = None
    response: dict[str, Any] | None = None


def _caption(text: str, *, limit: int = 1024) -> str:
    clean = " ".join(text.split()).strip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


class TelegramExporter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _require_config(self) -> tuple[str, str]:
        token = (self.settings.telegram_bot_token or "").strip()
        chat_id = str(self.settings.telegram_chat_id or "").strip()
        if not token or not chat_id:
            raise RenderValidationError(
                "Telegram не настроен: укажите ACF_TELEGRAM_BOT_TOKEN и ACF_TELEGRAM_CHAT_ID в .env"
            )
        return token, chat_id

    def send_video(
        self,
        *,
        video_path: Path,
        caption: str,
        chat_id: str | None = None,
    ) -> TelegramSendResult:
        token, default_chat_id = self._require_config()
        target_chat = str(chat_id or default_chat_id).strip()
        url = f"https://api.telegram.org/bot{token}/sendVideo"
        data = {
            "chat_id": target_chat,
            "caption": _caption(caption),
            "supports_streaming": "true",
        }
        try:
            with video_path.open("rb") as fh:
                files = {"video": (video_path.name, fh, "video/mp4")}
                response = httpx.post(url, data=data, files=files, timeout=120.0)
            payload = response.json()
        except RenderValidationError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RenderValidationError(f"Ошибка отправки в Telegram: {exc}") from exc

        if response.status_code >= 400 or not payload.get("ok", False):
            description = payload.get("description") if isinstance(payload, dict) else None
            raise RenderValidationError(
                f"Telegram API ошибка: {description or response.status_code}"
            )
        result = payload.get("result") if isinstance(payload, dict) else None
        message_id = result.get("message_id") if isinstance(result, dict) else None
        return TelegramSendResult(
            ok=True,
            chat_id=target_chat,
            message_id=int(message_id) if isinstance(message_id, int) else None,
            response=payload if isinstance(payload, dict) else None,
        )
