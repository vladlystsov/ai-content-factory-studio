from __future__ import annotations

import io
import json
import logging
import zipfile
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.config import Settings

LOGGER_NAME = "acf"
LOG_FILE_NAME = "acf.log"
_HANDLERS: dict[str, RotatingFileHandler] = {}


def log_dir(settings: Settings) -> Path:
    return settings.workspace_root / "logs"


def log_file(settings: Settings) -> Path:
    return log_dir(settings) / LOG_FILE_NAME


def setup_logging(settings: Settings) -> Path:
    """Attach a rotating file handler to the `acf` logger (idempotent)."""
    directory = log_dir(settings)
    directory.mkdir(parents=True, exist_ok=True)
    path = log_file(settings)
    key = str(path.resolve())
    handler = _HANDLERS.get(key)
    if handler is None:
        handler = RotatingFileHandler(
            path,
            maxBytes=settings.log_max_bytes,
            backupCount=settings.log_backups,
            encoding="utf-8",
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
        _HANDLERS[key] = handler
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    logger.propagate = False
    if handler not in logger.handlers:
        logger.addHandler(handler)
    return path


def tail_log(settings: Settings, lines: int = 200) -> dict[str, Any]:
    path = log_file(settings)
    if not path.is_file():
        return {"path": str(path), "size_bytes": 0, "lines": []}
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            tail = handle.readlines()[-lines:]
    except OSError as exc:
        return {"path": str(path), "size_bytes": 0, "lines": [], "error": str(exc)}
    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "lines": [line.rstrip("\n") for line in tail],
    }


def _log_files(settings: Settings) -> list[Path]:
    directory = log_dir(settings)
    if not directory.is_dir():
        return []
    return sorted(
        (item for item in directory.glob(f"{LOG_FILE_NAME}*") if item.is_file()),
        key=lambda item: item.name,
    )


def build_diagnostics_zip(settings: Settings, diagnostics: dict[str, Any]) -> bytes:
    """Bundle logs, diagnostics and sanitized settings into a single ZIP."""
    from app.services.settings_store import effective_settings

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "diagnostics.json",
            json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n",
        )
        archive.writestr(
            "settings.json",
            json.dumps(effective_settings(settings), ensure_ascii=False, indent=2) + "\n",
        )
        for path in _log_files(settings):
            archive.write(path, arcname=f"logs/{path.name}")
    return buffer.getvalue()


def export_filename(prefix: str = "acf-diagnostics") -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{stamp}.zip"
