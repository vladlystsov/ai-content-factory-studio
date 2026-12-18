from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings
from app.media.tools import find_ffmpeg_tool


@dataclass(frozen=True)
class CheckResult:
    id: str
    label: str
    status: str
    detail: str
    path: str | None = None


def _probe_version(executable: Path) -> str | None:
    try:
        completed = subprocess.run(
            [str(executable), "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    first_line = completed.stdout.splitlines()[0] if completed.stdout else ""
    return first_line.strip() or None


def _check_ffmpeg(name: str, configured: str | None) -> CheckResult:
    executable = find_ffmpeg_tool(name, configured)
    if executable is None:
        return CheckResult(
            id=f"media.{name}",
            label=name,
            status="error",
            detail=f"{name} not found. Install FFmpeg or set ACF_{name.upper()}_PATH.",
        )
    version = _probe_version(executable)
    if version is None:
        return CheckResult(
            id=f"media.{name}",
            label=name,
            status="error",
            detail=f"{name} found but failed to run",
            path=str(executable),
        )
    return CheckResult(
        id=f"media.{name}",
        label=name,
        status="ok",
        detail=version,
        path=str(executable),
    )


def _check_workspace(root: Path) -> CheckResult:
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / ".acf_write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        return CheckResult(
            id="storage.workspace",
            label="Workspace",
            status="error",
            detail=f"workspace is not writable: {exc}",
            path=str(root),
        )
    usage = shutil.disk_usage(root)
    free_gb = usage.free / (1024**3)
    status = "ok" if free_gb >= 2 else "warn"
    return CheckResult(
        id="storage.workspace",
        label="Workspace",
        status=status,
        detail=f"writable, {free_gb:.1f} GB free on disk",
        path=str(root),
    )


def _check_nvidia() -> CheckResult:
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return CheckResult(
            id="gpu.nvidia",
            label="NVIDIA GPU",
            status="warn",
            detail="nvidia-smi not found; CPU rendering will be used",
        )
    try:
        completed = subprocess.run(
            [executable, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return CheckResult(
            id="gpu.nvidia",
            label="NVIDIA GPU",
            status="warn",
            detail=f"nvidia-smi failed: {exc}",
        )
    if completed.returncode != 0 or not completed.stdout.strip():
        return CheckResult(
            id="gpu.nvidia",
            label="NVIDIA GPU",
            status="warn",
            detail="no NVIDIA GPU detected; CPU rendering will be used",
        )
    return CheckResult(
        id="gpu.nvidia",
        label="NVIDIA GPU",
        status="ok",
        detail=completed.stdout.strip().splitlines()[0],
    )


def _check_google(settings: Settings) -> CheckResult:
    if settings.google_configured:
        return CheckResult(
            id="auth.google",
            label="Google OAuth",
            status="ok",
            detail=f"configured (Drive scope mode: {settings.drive_scope})",
        )
    return CheckResult(
        id="auth.google",
        label="Google OAuth",
        status="warn",
        detail="GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET not set; local mode still works",
    )


def _check_token_key(settings: Settings) -> CheckResult:
    if settings.token_encryption_key:
        detail = "TOKEN_ENCRYPTION_KEY is set"
        ok = True
    elif settings.token_key_path.is_file():
        detail = "local key file exists in workspace"
        ok = True
    else:
        detail = "local key file will be created on first login"
        ok = False
    return CheckResult(
        id="storage.token_key",
        label="Token encryption",
        status="ok" if ok else "warn",
        detail=detail,
    )


def _check_llm(settings: Settings) -> CheckResult:
    provider = (settings.llm_provider or "none").strip().lower()
    if provider in {"", "none", "off", "disabled"}:
        return CheckResult(
            id="llm.provider",
            label="LLM (promo skills)",
            status="warn",
            detail="LLM disabled; promo plans use the deterministic fallback",
        )
    if provider != "ollama":
        return CheckResult(
            id="llm.provider",
            label="LLM (promo skills)",
            status="warn",
            detail=f"provider '{provider}' is configured but only ollama is supported",
        )
    url = settings.ollama_url.rstrip("/")
    try:
        response = httpx.get(
            f"{url}/api/tags", timeout=min(3.0, settings.llm_timeout_sec)
        )
        response.raise_for_status()
        data = response.json()
    except Exception as exc:  # noqa: BLE001 - diagnostics must never raise
        return CheckResult(
            id="llm.ollama",
            label="Ollama",
            status="warn",
            detail=f"not reachable at {url}: {exc}",
        )
    models = [
        str(item.get("name"))
        for item in data.get("models", [])
        if isinstance(item, dict) and item.get("name")
    ]
    if models and settings.llm_model not in models:
        available = ", ".join(models[:5])
        return CheckResult(
            id="llm.ollama",
            label="Ollama",
            status="warn",
            detail=f"model '{settings.llm_model}' is not pulled (available: {available})",
            path=url,
        )
    return CheckResult(
        id="llm.ollama",
        label="Ollama",
        status="ok",
        detail=f"reachable, model '{settings.llm_model}'",
        path=url,
    )


def _check_render_encoder(settings: Settings) -> CheckResult:
    executable = find_ffmpeg_tool("ffmpeg", settings.ffmpeg_path)
    if executable is None:
        return CheckResult(
            id="render.encoder",
            label="Video encoder",
            status="error",
            detail="ffmpeg not found; rendering is unavailable",
        )
    try:
        completed = subprocess.run(
            [str(executable), "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return CheckResult(
            id="render.encoder",
            label="Video encoder",
            status="warn",
            detail=f"failed to list encoders: {exc}",
        )
    has_nvenc = "h264_nvenc" in (completed.stdout or "")
    requested = (settings.render_encoder or "auto").strip().lower()
    if requested == "nvenc" and not has_nvenc:
        return CheckResult(
            id="render.encoder",
            label="Video encoder",
            status="error",
            detail="ACF_RENDER_ENCODER=nvenc, but this ffmpeg build has no h264_nvenc",
        )
    if has_nvenc:
        return CheckResult(
            id="render.encoder",
            label="Video encoder",
            status="ok",
            detail=f"h264_nvenc available (requested: {requested})",
        )
    return CheckResult(
        id="render.encoder",
        label="Video encoder",
        status="warn",
        detail=f"h264_nvenc unavailable; libx264 CPU fallback will be used (requested: {requested})",
    )


def _check_telegram(settings: Settings) -> CheckResult:
    configured = bool(settings.telegram_bot_token and settings.telegram_chat_id)
    return CheckResult(
        id="export.telegram",
        label="Telegram export",
        status="ok" if configured else "warn",
        detail=(
            "bot token and chat id are configured"
            if configured
            else "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID are not set"
        ),
    )


def _directory_size(path: Path) -> int:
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


def _check_cache(settings: Settings) -> CheckResult:
    cache = settings.workspace_root / "cache"
    size = _directory_size(cache)
    size_gb = size / (1024**3)
    status = "ok" if size_gb < 10 else "warn"
    detail = f"{size_gb:.2f} GB in local cache"
    if status == "warn":
        detail += "; clear it from Settings if disk space is low"
    return CheckResult(
        id="storage.cache",
        label="Local cache",
        status=status,
        detail=detail,
        path=str(cache),
    )


def run_diagnostics(settings: Settings) -> dict[str, Any]:
    """Inspect local environment and return a JSON-serializable report."""
    checks: list[CheckResult] = [
        CheckResult(
            id="runtime.python",
            label="Python",
            status="ok" if sys.version_info >= (3, 11) else "error",
            detail=f"{platform.python_version()} ({sys.executable})",
        ),
        _check_ffmpeg("ffmpeg", settings.ffmpeg_path),
        _check_ffmpeg("ffprobe", settings.ffprobe_path),
        _check_nvidia(),
        _check_render_encoder(settings),
        _check_workspace(settings.workspace_root),
        _check_cache(settings),
        _check_google(settings),
        _check_token_key(settings),
        _check_llm(settings),
        _check_telegram(settings),
    ]

    if any(check.status == "error" for check in checks):
        overall = "error"
    elif any(check.status == "warn" for check in checks):
        overall = "warn"
    else:
        overall = "ok"

    return {
        "status": overall,
        "platform": platform.platform(),
        "generated_at": datetime.now(UTC).isoformat(),
        "workspace_root": str(settings.workspace_root),
        "checks": [asdict(check) for check in checks],
    }
