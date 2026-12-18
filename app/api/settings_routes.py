from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response

from app.api.deps import AuthDep, SettingsDep
from app.services.diagnostics import run_diagnostics
from app.services.logs import build_diagnostics_zip, export_filename, log_file, tail_log
from app.services.settings_store import (
    SettingsUpdate,
    effective_settings,
    reset_overrides,
    update_overrides,
)

router = APIRouter(prefix="/api")


def _cache_dir(settings: SettingsDep) -> Path:
    return settings.workspace_root / "cache"


def _dir_size(path: Path) -> int:
    total = 0
    if not path.is_dir():
        return total
    for child in path.rglob("*"):
        try:
            if child.is_file():
                total += child.stat().st_size
        except OSError:
            continue
    return total


@router.get("/settings/effective")
def get_effective_settings(auth: AuthDep, settings: SettingsDep) -> dict[str, Any]:
    _ = auth
    return effective_settings(settings)


@router.put("/settings")
def put_settings(
    body: SettingsUpdate,
    auth: AuthDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    _ = auth
    update_overrides(settings, body)
    return effective_settings(settings)


@router.post("/settings/reset")
def reset_settings(auth: AuthDep, settings: SettingsDep) -> dict[str, Any]:
    _ = auth
    reset_overrides(settings)
    return effective_settings(settings)


@router.get("/settings/cache")
def get_cache(auth: AuthDep, settings: SettingsDep) -> dict[str, Any]:
    _ = auth
    path = _cache_dir(settings)
    files = [item for item in path.rglob("*") if item.is_file()] if path.is_dir() else []
    return {
        "path": str(path),
        "size_bytes": _dir_size(path),
        "files": len(files),
    }


@router.post("/settings/cache/clear")
def clear_cache(auth: AuthDep, settings: SettingsDep) -> dict[str, Any]:
    _ = auth
    path = _cache_dir(settings)
    freed = _dir_size(path)
    if path.is_dir():
        for child in path.iterdir():
            try:
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
            except OSError:
                continue
    return {"path": str(path), "freed_bytes": freed, "size_bytes": _dir_size(path)}


@router.get("/settings/logs")
def get_logs(
    auth: AuthDep,
    settings: SettingsDep,
    lines: Annotated[int, Query(ge=1, le=5000)] = 200,
) -> dict[str, Any]:
    _ = auth
    return tail_log(settings, lines)


@router.get("/settings/logs/export")
def export_logs(auth: AuthDep, settings: SettingsDep) -> Response:
    _ = auth
    diagnostics = run_diagnostics(settings)
    payload = build_diagnostics_zip(settings, diagnostics)
    filename = export_filename()
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/settings/logs/path")
def log_path(auth: AuthDep, settings: SettingsDep) -> dict[str, Any]:
    _ = auth
    return {"path": str(log_file(settings))}


__all__ = ["router"]
