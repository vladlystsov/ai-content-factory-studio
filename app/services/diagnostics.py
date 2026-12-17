from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from app.config import Settings


@dataclass(frozen=True)
class CheckResult:
    id: str
    label: str
    status: str
    detail: str
    path: str | None = None


def _find_ffmpeg_tool(name: str, configured: str | None) -> Path | None:
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured))

    found = shutil.which(name)
    if found:
        candidates.append(Path(found))

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        winget_root = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            for package_dir in winget_root.glob("Gyan.FFmpeg*"):
                candidates.extend(package_dir.glob(f"**/bin/{name}.exe"))

    candidates.extend(
        [
            Path(r"C:\ffmpeg\bin") / f"{name}.exe",
            Path(r"C:\Program Files\ffmpeg\bin") / f"{name}.exe",
        ]
    )

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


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
    executable = _find_ffmpeg_tool(name, configured)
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


def run_diagnostics(settings: Settings) -> dict:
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
        _check_workspace(settings.workspace_root),
        _check_google(settings),
        _check_token_key(settings),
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
        "checks": [asdict(check) for check in checks],
    }
