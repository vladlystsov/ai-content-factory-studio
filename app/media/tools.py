from __future__ import annotations

import os
import shutil
from pathlib import Path


def find_ffmpeg_tool(name: str, configured: str | None) -> Path | None:
    """Locate an FFmpeg tool (`ffmpeg`/`ffprobe`) on PATH, in WinGet packages or common dirs."""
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
