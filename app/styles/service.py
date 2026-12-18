from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from app.assets.service import sanitize_filename
from app.config import Settings
from app.contracts import FontItem, StylePreset, StylePresetCreate, SubtitleStyle
from app.footage.errors import FontNotFound, FontValidationError, StyleValidationError
from app.styles.fonts import SUPPORTED_EXTENSIONS, inspect_font

MAX_FONT_BYTES = 20 * 1024 * 1024
FONT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

BUNDLED_FONTS: tuple[FontItem, ...] = (
    FontItem(
        id="bundled-inter",
        family="Inter",
        style="Regular",
        weight=400,
        has_cyrillic=True,
        license="OFL-1.1",
        source="bundled",
        url=None,
    ),
    FontItem(
        id="bundled-pt-sans",
        family="PT Sans",
        style="Regular",
        weight=400,
        has_cyrillic=True,
        license="OFL-1.1",
        source="bundled",
        url=None,
    ),
    FontItem(
        id="bundled-montserrat",
        family="Montserrat",
        style="SemiBold",
        weight=600,
        has_cyrillic=True,
        license="OFL-1.1",
        source="bundled",
        url=None,
    ),
    FontItem(
        id="bundled-noto-sans",
        family="Noto Sans",
        style="Regular",
        weight=400,
        has_cyrillic=True,
        license="OFL-1.1",
        source="bundled",
        url=None,
    ),
)

BUNDLED_PRESETS: tuple[StylePreset, ...] = (
    StylePreset(
        id="hook-dark-01",
        name="Hook Dark",
        kind="hook",
        builtin=True,
        config=SubtitleStyle(
            font_family="Inter",
            font_size=72,
            color="#FFFFFF",
            outline_color="#000000",
            outline_width=6,
            shadow=2,
            animation="pop",
            karaoke=False,
        ),
    ),
    StylePreset(
        id="lyrics-clean-01",
        name="Lyrics Clean",
        kind="lyrics",
        builtin=True,
        config=SubtitleStyle(
            font_family="PT Sans",
            font_size=52,
            color="#FFFFFF",
            outline_color="#111111",
            outline_width=4,
            shadow=1,
            animation="fade",
        ),
    ),
    StylePreset(
        id="lyrics-karaoke-01",
        name="Lyrics Karaoke",
        kind="lyrics",
        builtin=True,
        config=SubtitleStyle(
            font_family="Inter",
            font_size=54,
            color="#C8F560",
            outline_color="#000000",
            outline_width=5,
            animation="pop",
            karaoke=True,
        ),
    ),
    StylePreset(
        id="caption-pill-01",
        name="Caption Pill",
        kind="caption",
        builtin=True,
        config=SubtitleStyle(
            font_family="Noto Sans",
            font_size=42,
            color="#FFFFFF",
            outline_color="#000000",
            outline_width=2,
            box=True,
            animation="slide",
        ),
    ),
)


class StyleService:
    """User-scoped font uploads and style presets (file-backed skeleton)."""

    def __init__(self, *, settings: Settings) -> None:
        self.settings = settings

    # ------------------------------------------------------------------ paths
    def _user_dir(self, user_id: str) -> Path:
        return self.settings.workspace_root / user_id

    def _fonts_dir(self, user_id: str) -> Path:
        return self._user_dir(user_id) / "fonts"

    def _presets_path(self, user_id: str) -> Path:
        return self._user_dir(user_id) / "style_presets.json"

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    # ------------------------------------------------------------------ fonts
    def list_fonts(self, user_id: str) -> list[FontItem]:
        fonts = list(BUNDLED_FONTS)
        fonts_dir = self._fonts_dir(user_id)
        if not fonts_dir.is_dir():
            return fonts
        for meta_path in sorted(fonts_dir.glob("*.json")):
            try:
                payload = json.loads(meta_path.read_text(encoding="utf-8"))
                fonts.append(FontItem.model_validate(payload))
            except (OSError, ValueError):
                continue
        return fonts

    def upload_font(self, *, user_id: str, filename: str, data: bytes) -> FontItem:
        clean_name = sanitize_filename(filename)
        suffix = Path(clean_name).suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise FontValidationError(
                f"Формат шрифта не поддерживается: {suffix or 'без расширения'} (доступно: {allowed})"
            )
        if not data:
            raise FontValidationError("Файл шрифта пустой")
        if len(data) > MAX_FONT_BYTES:
            raise FontValidationError(
                f"Шрифт слишком большой (максимум {MAX_FONT_BYTES // (1024 * 1024)} МБ)"
            )
        probe = inspect_font(data, fallback_name=clean_name)
        font_id = uuid.uuid4().hex
        font_item = FontItem(
            id=font_id,
            family=probe.family,
            style=probe.style,
            weight=probe.weight,
            has_cyrillic=probe.has_cyrillic,
            license="user-uploaded",
            source="user",
            url=f"/api/fonts/{font_id}/file",
        )
        fonts_dir = self._fonts_dir(user_id)
        self._atomic_write(fonts_dir / f"{font_id}__{clean_name}", data)
        self._atomic_write(
            fonts_dir / f"{font_id}.json",
            (font_item.model_dump_json(indent=2) + "\n").encode("utf-8"),
        )
        return font_item

    def resolve_font_file(self, *, user_id: str, font_id: str) -> tuple[Path, str]:
        if not FONT_ID_PATTERN.match(font_id):
            raise FontNotFound(font_id)
        fonts_dir = self._fonts_dir(user_id)
        if not fonts_dir.is_dir():
            raise FontNotFound(font_id)
        for path in fonts_dir.glob(f"{font_id}__*"):
            if path.is_file():
                suffix = path.suffix.lower()
                mime = {
                    ".ttf": "font/ttf",
                    ".otf": "font/otf",
                    ".woff": "font/woff",
                }.get(suffix, "application/octet-stream")
                return path, mime
        raise FontNotFound(font_id)

    # ------------------------------------------------------------------ presets
    def _load_custom_presets(self, user_id: str) -> list[StylePreset]:
        path = self._presets_path(user_id)
        if not path.is_file():
            return []
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(payload, list):
            return []
        presets: list[StylePreset] = []
        for item in payload:
            try:
                presets.append(StylePreset.model_validate(item))
            except ValueError:
                continue
        return presets

    def _save_custom_presets(self, user_id: str, presets: list[StylePreset]) -> None:
        text = json.dumps(
            [preset.model_dump(mode="json") for preset in presets],
            ensure_ascii=False,
            indent=2,
        )
        self._atomic_write(self._presets_path(user_id), (text + "\n").encode("utf-8"))

    def list_presets(self, user_id: str) -> list[StylePreset]:
        return list(BUNDLED_PRESETS) + self._load_custom_presets(user_id)

    def get_preset(self, user_id: str, preset_id: str) -> StylePreset | None:
        for preset in self.list_presets(user_id):
            if preset.id == preset_id:
                return preset
        return None

    def create_preset(self, *, user_id: str, payload: StylePresetCreate) -> StylePreset:
        name = payload.name.strip()
        if not name:
            raise StyleValidationError("Название пресета не может быть пустым")
        custom = self._load_custom_presets(user_id)
        preset = StylePreset(
            id=f"preset-{uuid.uuid4().hex[:12]}",
            name=name,
            kind=payload.kind,
            config=payload.config,
            builtin=False,
        )
        custom.append(preset)
        self._save_custom_presets(user_id, custom)
        return preset

    def resolve_style(self, user_id: str, style_id: str | None) -> SubtitleStyle:
        if not style_id:
            return BUNDLED_PRESETS[0].config
        preset = self.get_preset(user_id, style_id)
        if preset is None:
            raise StyleValidationError(f"Стиль не найден: {style_id}")
        return preset.config

    @staticmethod
    def summary_payload() -> dict[str, Any]:
        return {
            "builtin_presets": [preset.id for preset in BUNDLED_PRESETS],
            "bundled_fonts": [font.id for font in BUNDLED_FONTS],
        }
