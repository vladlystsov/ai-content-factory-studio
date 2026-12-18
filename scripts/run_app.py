from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _ensure_frontend() -> None:
    dist = ROOT / "web" / "dist" / "index.html"
    if dist.is_file():
        return
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    web_dir = ROOT / "web"
    if not (web_dir / "node_modules").is_dir():
        subprocess.run(
            [npm, "install", "--no-audit", "--no-fund"],
            cwd=web_dir,
            check=True,
        )
    subprocess.run([npm, "run", "build"], cwd=web_dir, check=True)


def _wait_and_open(host: str, port: int, url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            if sock.connect_ex((host, port)) == 0:
                webbrowser.open(url)
                return
        time.sleep(0.25)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start ACF Studio (local server + browser)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser")
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn auto-reload")
    parser.add_argument("--host", default=None, help="Bind host (default: ACF_HOST)")
    parser.add_argument("--port", type=int, default=None, help="Bind port (default: ACF_PORT)")
    parser.add_argument("--skip-build", action="store_true", help="Skip the web/dist check")
    args = parser.parse_args(argv)

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app.config import get_settings

    settings = get_settings()
    host = args.host or settings.host
    port = args.port or settings.port

    if not args.skip_build:
        _ensure_frontend()
    if not args.no_browser:
        url_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
        url = f"http://{url_host}:{port}"
        threading.Thread(
            target=_wait_and_open,
            args=(url_host, port, url, 30.0),
            daemon=True,
        ).start()

    import uvicorn

    uvicorn.run("app.main:app", host=host, port=port, reload=args.reload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
