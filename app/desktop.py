from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from app.paths import app_dir, bundle_root, is_frozen


def _ensure_frontend() -> None:
    dist = bundle_root() / "web" / "dist" / "index.html"
    if dist.is_file():
        return
    if is_frozen():
        raise RuntimeError("web/dist is missing from the desktop bundle")
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    web_dir = bundle_root() / "web"
    if not (web_dir / "node_modules").is_dir():
        subprocess.run(
            [npm, "install", "--no-audit", "--no-fund"],
            cwd=web_dir,
            check=True,
        )
    subprocess.run([npm, "run", "build"], cwd=web_dir, check=True)


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def _health_ok(url: str) -> bool:
    try:
        import httpx

        response = httpx.get(f"{url}/api/health", timeout=1.0)
        return response.status_code == 200 and response.json().get("status") == "ok"
    except Exception:  # noqa: BLE001 - any failure means "not ready yet"
        return False


def _wait_for_health(url: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _health_ok(url):
            return True
        time.sleep(0.25)
    return False


def _wait_and_open_browser(host: str, port: int, url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _port_open(host, port):
            webbrowser.open(url)
            return
        time.sleep(0.25)


def _webview_available() -> bool:
    try:
        import webview  # noqa: F401
    except Exception:  # noqa: BLE001 - optional dependency
        return False
    return True


def _run_browser(*, host: str, port: int, reload: bool, no_browser: bool, skip_build: bool) -> int:
    if not skip_build:
        _ensure_frontend()
    url_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    url = f"http://{url_host}:{port}"
    if _health_ok(url):
        print(f"ACF Studio is already running at {url}")
        if not no_browser:
            webbrowser.open(url)
        return 0
    if not no_browser:
        threading.Thread(
            target=_wait_and_open_browser,
            args=(url_host, port, url, 30.0),
            daemon=True,
        ).start()
    import uvicorn

    uvicorn.run("app.main:app", host=host, port=port, reload=reload)
    return 0


def _run_window(*, host: str, port: int, skip_build: bool, no_browser: bool) -> int:
    if not _webview_available():
        print("pywebview is not installed; falling back to the browser.")
        print("Install desktop extras with: pip install -r requirements-desktop.txt")
        return _run_browser(
            host=host, port=port, reload=False, no_browser=no_browser, skip_build=skip_build
        )
    if not skip_build:
        _ensure_frontend()
    url_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    url = f"http://{url_host}:{port}"

    server = None
    server_thread: threading.Thread | None = None
    if not _health_ok(url):
        import uvicorn

        config = uvicorn.Config(
            "app.main:app",
            host=host,
            port=port,
            log_level="info",
            reload=False,
        )
        server = uvicorn.Server(config)
        server_thread = threading.Thread(target=server.run, name="acf-uvicorn", daemon=True)
        server_thread.start()
        if not _wait_for_health(url, 30.0):
            print(
                f"ACF Studio backend did not start on {url}. "
                "See workspace/logs/acf.log or run scripts\\run.ps1 for details.",
                file=sys.stderr,
            )
            server.should_exit = True
            server_thread.join(timeout=5)
            return 1
    else:
        print(f"ACF Studio is already running at {url}; opening the window.")

    import webview

    try:
        webview.create_window(
            "ACF Studio",
            url,
            width=1440,
            height=920,
            min_size=(1100, 700),
        )
        webview.start()
    except Exception as exc:  # noqa: BLE001 - fall back to the browser on any GUI failure
        print(f"Desktop window failed: {exc}")
        print(f"Opening {url} in the default browser. Press Ctrl+C to stop.")
        webbrowser.open(url)
        try:
            if server_thread is not None:
                server_thread.join()
            else:
                input()
        except (KeyboardInterrupt, EOFError):
            pass
    finally:
        if server is not None:
            server.should_exit = True
        if server_thread is not None:
            server_thread.join(timeout=5)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Start ACF Studio (local server + UI)")
    parser.add_argument("-Window", "--window", dest="window", action="store_true")
    parser.add_argument("-Browser", "--browser", dest="browser", action="store_true")
    parser.add_argument("-NoBrowser", "--no-browser", dest="no_browser", action="store_true")
    parser.add_argument("-Reload", "--reload", dest="reload", action="store_true")
    parser.add_argument("-Host", "--host", dest="host", default=None)
    parser.add_argument("-Port", "--port", dest="port", type=int, default=None)
    parser.add_argument("-SkipBuild", "--skip-build", dest="skip_build", action="store_true")
    return parser


def main(argv: list[str] | None = None, *, default_window: bool | None = None) -> int:
    # In a frozen PyInstaller build, resolve `.env` and relative paths next to the exe.
    if is_frozen():
        os.chdir(app_dir())
    args = _build_parser().parse_args(argv)
    if str(Path(__file__).resolve().parent.parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

    from app.config import get_settings

    settings = get_settings()
    host = args.host or settings.host
    port = args.port or settings.port

    want_window = args.window or (default_window if default_window is not None else is_frozen())
    if args.browser or args.reload:
        want_window = False
    if want_window:
        return _run_window(
            host=host,
            port=port,
            skip_build=args.skip_build,
            no_browser=args.no_browser,
        )
    return _run_browser(
        host=host,
        port=port,
        reload=args.reload,
        no_browser=args.no_browser,
        skip_build=args.skip_build,
    )
