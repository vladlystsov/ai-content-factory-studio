from __future__ import annotations

import sys
from pathlib import Path

from app import paths
from app.desktop import _build_parser


def _fake_exe(tmp_path: Path) -> Path:
    exe_dir = tmp_path / "ACF Studio"
    exe_dir.mkdir()
    exe = exe_dir / ("ACF Studio.exe" if sys.platform == "win32" else "ACF Studio")
    exe.write_bytes(b"")
    return exe


def test_source_tree_paths() -> None:
    root = Path(__file__).resolve().parents[1]
    assert paths.is_frozen() is False
    assert paths.bundle_root() == root
    assert paths.app_dir() == root


def test_frozen_paths_use_meipass_and_exe_dir(monkeypatch, tmp_path) -> None:
    internal = tmp_path / "_internal"
    internal.mkdir()
    exe = _fake_exe(tmp_path)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(internal), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))

    assert paths.is_frozen() is True
    assert paths.bundle_root() == internal
    assert paths.app_dir() == exe.parent


def test_frozen_paths_without_meipass_use_exe_dir(monkeypatch, tmp_path) -> None:
    internal = tmp_path / "_internal"
    internal.mkdir()
    exe = _fake_exe(tmp_path)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))

    assert paths.bundle_root() == exe.parent
    assert paths.app_dir() == exe.parent


def test_desktop_parser_accepts_powershell_and_posix_flags() -> None:
    parser = _build_parser()
    assert parser.parse_args(["-Window", "-NoBrowser", "-Port", "8098"]).port == 8098
    assert parser.parse_args(["-Window", "-NoBrowser"]).window is True
    assert parser.parse_args(["--browser", "--skip-build", "--port", "8099"]).port == 8099
    assert parser.parse_args([]).window is False
