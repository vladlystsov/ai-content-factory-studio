from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import requests

from config import Settings

logger = logging.getLogger(__name__)


class TelegramNotifier:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.enabled = settings.telegram_enabled()
        self.base_url = f"https://api.telegram.org/bot{settings.telegram_bot_token}"

    def send_promo_package(
        self,
        *,
        video_paths: list[Path],
        promo_plan_path: Path,
        caption: Optional[str] = None,
    ) -> None:
        if not self.enabled:
            logger.info("Telegram not configured; skipping notification")
            return

        # Send text plan first (or as caption fallback)
        plan_text = ""
        if promo_plan_path.exists():
            plan_text = promo_plan_path.read_text(encoding="utf-8")

        header = caption or "Новый промо-пакет готов."
        self._send_text(f"{header}\n\n{self._truncate(plan_text, 3800)}")

        for vp in video_paths:
            if not vp.exists():
                logger.warning("Video not found for Telegram send: %s", vp)
                continue
            self._send_video(vp, caption=vp.name)

        # Also send the markdown file as document for convenience
        if promo_plan_path.exists():
            self._send_document(promo_plan_path, caption="promo_plan.md")

    def _send_text(self, text: str) -> None:
        url = self.base_url + "/sendMessage"
        payload = {
            "chat_id": self.settings.telegram_chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        try:
            resp = requests.post(url, json=payload, timeout=60)
            if resp.status_code >= 400:
                logger.error("Telegram sendMessage failed: %s %s", resp.status_code, resp.text[:500])
        except Exception:
            logger.exception("Telegram sendMessage error")

    def _send_video(self, video_path: Path, caption: str = "") -> None:
        url = self.base_url + "/sendVideo"
        data = {
            "chat_id": self.settings.telegram_chat_id,
            "caption": caption[:1024],
            "supports_streaming": "true",
        }
        try:
            with open(video_path, "rb") as f:
                files = {"video": (video_path.name, f, "video/mp4")}
                resp = requests.post(url, data=data, files=files, timeout=300)
            if resp.status_code >= 400:
                logger.error("Telegram sendVideo failed for %s: %s %s", video_path.name, resp.status_code, resp.text[:500])
        except Exception:
            logger.exception("Telegram sendVideo error for %s", video_path)

    def _send_document(self, doc_path: Path, caption: str = "") -> None:
        url = self.base_url + "/sendDocument"
        data = {
            "chat_id": self.settings.telegram_chat_id,
            "caption": caption[:1024],
        }
        try:
            with open(doc_path, "rb") as f:
                files = {"document": (doc_path.name, f)}
                resp = requests.post(url, data=data, files=files, timeout=120)
            if resp.status_code >= 400:
                logger.error("Telegram sendDocument failed: %s %s", resp.status_code, resp.text[:500])
        except Exception:
            logger.exception("Telegram sendDocument error for %s", doc_path)

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        return text[: limit - 20].rstrip() + "\n\n...[truncated]"
