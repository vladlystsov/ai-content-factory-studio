from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from typing import Protocol

logger = logging.getLogger(__name__)

JobTask = Callable[[], None]


class JobQueue(Protocol):
    def submit(self, job_id: str, task: JobTask) -> None: ...

    def shutdown(self) -> None: ...


class InlineJobQueue:
    """Runs jobs immediately in the calling thread (tests / single-process debugging)."""

    def submit(self, job_id: str, task: JobTask) -> None:
        task()

    def shutdown(self) -> None:
        return None


class LocalJobQueue:
    """Single background worker thread + FIFO queue for the local-first MVP."""

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[str, JobTask] | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._closed = False

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("job queue is shut down")
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._loop, name="acf-job-worker", daemon=True
                )
                self._thread.start()

    def submit(self, job_id: str, task: JobTask) -> None:
        self._ensure_worker()
        self._queue.put((job_id, task))

    def _loop(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                job_id, task = item
                try:
                    task()
                except Exception:  # pragma: no cover - defensive, runtime handles errors
                    logger.exception("job %s crashed outside runtime", job_id)
            finally:
                self._queue.task_done()

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Block until all queued jobs have run (used by tests)."""
        with self._lock:
            thread = self._thread
        if thread is None or not thread.is_alive():
            return True
        if timeout is None:
            self._queue.join()
            return True
        deadline = threading.Event()
        done = threading.Event()

        def _watcher() -> None:
            self._queue.join()
            done.set()

        watcher = threading.Thread(target=_watcher, daemon=True)
        watcher.start()
        done.wait(timeout)
        deadline.set()
        return done.is_set()

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            thread = self._thread
        if thread is not None and thread.is_alive():
            self._queue.put(None)
            thread.join(timeout=5.0)
