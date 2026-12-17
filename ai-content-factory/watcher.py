from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from config import AUDIO_EXTENSIONS, IGNORED_EXTENSIONS, IGNORED_PREFIXES, Settings, TrackCategory

logger = logging.getLogger(__name__)

FileReadyCallback = Callable[[Path, TrackCategory], None]


def is_temporary_or_hidden(path: Path) -> bool:
    name = path.name
    if not name:
        return True
    if name.startswith(IGNORED_PREFIXES):
        return True
    # also ignore common cloud temp patterns like "._file" or files ending with .tmp
    suffix = path.suffix.lower()
    if suffix in IGNORED_EXTENSIONS:
        return True
    # some sync tools create files like "foo.mp3.part" or "foo.mp3.YaDownload"
    lower = name.lower()
    if lower.endswith(".yadownload") or lower.endswith(".gsdownload") or lower.endswith(".~tmp"):
        return True
    return False


def is_supported_audio(path: Path) -> bool:
    return path.suffix.lower() in AUDIO_EXTENSIONS


class _DebouncedHandler(FileSystemEventHandler):
    def __init__(self, watcher: "FileWatcher") -> None:
        super().__init__()
        self._watcher = watcher

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._watcher._on_fs_event(Path(event.src_path))

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._watcher._on_fs_event(Path(event.src_path))

    def on_moved(self, event: FileSystemEvent) -> None:
        # When a temp file is atomically renamed to the final name, we get a move.
        if not event.is_directory:
            dest = getattr(event, "dest_path", None)
            if dest:
                self._watcher._on_fs_event(Path(dest))


class FileWatcher:
    def __init__(
        self,
        settings: Settings,
        on_file_ready: FileReadyCallback,
        *,
        stability_seconds: float = 3.0,
        poll_interval: float = 1.0,
    ) -> None:
        self.settings = settings
        self.on_file_ready = on_file_ready
        self.stability_seconds = stability_seconds
        self.poll_interval = poll_interval
        self._observer: Optional[Observer] = None
        self._stop_event = threading.Event()
        self._inflight: set[str] = set()
        self._inflight_lock = threading.Lock()
        self._pending_timers: dict[str, threading.Timer] = {}
        self._timers_lock = threading.Lock()

    def start(self) -> None:
        if self._observer is not None:
            return
        self._stop_event.clear()
        handler = _DebouncedHandler(self)
        observer = Observer()
        for category, folder in self.settings.input_dirs().items():
            folder.mkdir(parents=True, exist_ok=True)
            observer.schedule(handler, str(folder), recursive=False)
            logger.info("Watching folder: %s (%s)", folder, category.value)
        observer.daemon = True
        observer.start()
        self._observer = observer

    def stop(self) -> None:
        self._stop_event.set()
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=10)
            self._observer = None
        with self._timers_lock:
            for t in self._pending_timers.values():
                t.cancel()
            self._pending_timers.clear()

    def scan_existing(self) -> None:
        """Scan input folders for files that are already present (e.g. synced overnight)."""
        for category, folder in self.settings.input_dirs().items():
            if not folder.exists():
                continue
            for path in sorted(folder.iterdir()):
                if not path.is_file():
                    continue
                if not self._is_candidate(path):
                    continue
                logger.info("Found existing candidate: %s", path)
                self._submit_when_stable(path)

    def _is_candidate(self, path: Path) -> bool:
        if is_temporary_or_hidden(path):
            return False
        if not is_supported_audio(path):
            return False
        category = self.settings.category_for_path(path)
        return category is not None

    def _on_fs_event(self, path: Path) -> None:
        if not self._is_candidate(path):
            return
        # Debounce: wait a short moment before starting stability checks, because
        # cloud sync may emit multiple modified events.
        self._debounce(path, delay=1.0)

    def _debounce(self, path: Path, delay: float) -> None:
        key = str(path)
        with self._timers_lock:
            existing = self._pending_timers.get(key)
            if existing:
                existing.cancel()
            timer = threading.Timer(delay, self._submit_when_stable, args=(path,))
            timer.daemon = True
            self._pending_timers[key] = timer
            timer.start()

    def _submit_when_stable(self, path: Path) -> None:
        key = str(path)
        with self._timers_lock:
            self._pending_timers.pop(key, None)

        with self._inflight_lock:
            if key in self._inflight:
                return
            self._inflight.add(key)

        thread = threading.Thread(target=self._wait_and_dispatch, args=(path,), daemon=True)
        thread.start()

    def _wait_and_dispatch(self, path: Path) -> None:
        key = str(path)
        try:
            if not self._wait_for_stable_size(path):
                logger.warning("File did not become stable, skipping: %s", path)
                return
            if not path.exists() or not path.is_file():
                return
            category = self.settings.category_for_path(path)
            if category is None:
                logger.warning("Could not determine category for file: %s", path)
                return
            logger.info("File ready: %s (category=%s)", path, category.value)
            try:
                self.on_file_ready(path, category)
            except Exception:
                logger.exception("Error while processing file: %s", path)
        finally:
            with self._inflight_lock:
                self._inflight.discard(key)

    def _wait_for_stable_size(self, path: Path) -> bool:
        """
        Wait until file size is unchanged for `stability_seconds`.
        Returns False if file disappears or timeout-like guard triggers.
        """
        stable_for = 0.0
        last_size: Optional[int] = None
        # Guard against infinite wait (e.g. broken sync). 30 minutes max.
        max_wait_seconds = 30 * 60
        waited = 0.0

        while not self._stop_event.is_set() and waited < max_wait_seconds:
            if not path.exists():
                # File may be in the middle of atomic replace; give it a moment.
                time.sleep(self.poll_interval)
                waited += self.poll_interval
                stable_for = 0.0
                last_size = None
                continue
            try:
                size = path.stat().st_size
            except OSError:
                time.sleep(self.poll_interval)
                waited += self.poll_interval
                continue

            if size <= 0:
                # Still being created
                last_size = size
                stable_for = 0.0
            elif last_size is not None and size == last_size:
                stable_for += self.poll_interval
                if stable_for >= self.stability_seconds:
                    # One extra sanity check: try to open for read
                    if self._can_open_read(path):
                        return True
                    stable_for = 0.0
            else:
                stable_for = 0.0
                last_size = size

            time.sleep(self.poll_interval)
            waited += self.poll_interval

        return False

    @staticmethod
    def _can_open_read(path: Path) -> bool:
        try:
            with open(path, "rb") as f:
                f.read(1024)
            return True
        except OSError:
            return False
