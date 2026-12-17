from __future__ import annotations

import socket
import uuid

from app.config import Settings

_DEVICE_FILE_NAME = ".device_id"


def resolve_device_id(settings: Settings) -> str:
    """Stable per-install device id used for manifest conflict resolution."""
    if settings.device_id:
        return settings.device_id

    path = settings.workspace_root / _DEVICE_FILE_NAME
    if path.is_file():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value

    value = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    return value
