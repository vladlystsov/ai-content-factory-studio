from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.base import Database
from app.db.models import Job
from app.jobs.queue import InlineJobQueue, JobQueue, JobTask, LocalJobQueue
from app.utils.time import utcnow

logger = logging.getLogger(__name__)


class JobCancelled(Exception):
    """Raised by a handler when the user cancelled the job."""


@dataclass
class JobContext:
    job_id: str
    type: str
    project_id: str
    payload: dict[str, Any]
    db: Session
    settings: Settings
    _check_cancelled: Callable[[], bool]

    def is_cancelled(self) -> bool:
        return self._check_cancelled()

    def check_cancelled(self) -> None:
        if self.is_cancelled():
            raise JobCancelled()

    def progress(self, stage: str, value: float) -> None:
        self.check_cancelled()
        job = self.db.get(Job, self.job_id)
        if job is None:
            raise JobCancelled()
        job.stage = stage[:64]
        job.progress = round(max(0.0, min(1.0, float(value))), 4)
        self.db.commit()


JobHandler = Callable[[JobContext], dict[str, Any] | None]


class JobRuntime:
    """Owns the job queue and executes registered handlers with their own DB session."""

    def __init__(
        self,
        *,
        database: Database,
        settings: Settings,
        handlers: dict[str, JobHandler],
        queue: JobQueue | None = None,
    ) -> None:
        self.database = database
        self.settings = settings
        self.handlers = dict(handlers)
        if queue is not None:
            self.queue: JobQueue = queue
        elif settings.jobs_inline:
            self.queue = InlineJobQueue()
        else:
            self.queue = LocalJobQueue()

    def submit(self, job_id: str, job_type: str) -> None:
        if job_type not in self.handlers:
            raise ValueError(f"unknown job type: {job_type}")
        task: JobTask = lambda: self._execute(job_id, job_type)  # noqa: E731
        self.queue.submit(job_id, task)

    def _is_cancel_requested(self, job_id: str) -> bool:
        session = self.database.session_factory()
        try:
            value = session.scalar(select(Job.cancel_requested).where(Job.id == job_id))
            return bool(value)
        finally:
            session.close()

    def _execute(self, job_id: str, job_type: str) -> None:
        session = self.database.session_factory()
        try:
            job = session.get(Job, job_id)
            if job is None or job.status != "queued":
                return
            job.status = "running"
            job.started_at = utcnow()
            job.stage = "starting"
            job.progress = max(job.progress, 0.01)
            session.commit()

            handler = self.handlers[job_type]
            ctx = JobContext(
                job_id=job_id,
                type=job_type,
                project_id=job.project_id,
                payload=dict(job.payload_json or {}),
                db=session,
                settings=self.settings,
                _check_cancelled=lambda: self._is_cancel_requested(job_id),
            )
            try:
                result = handler(ctx)
            except JobCancelled:
                session.rollback()
                job = session.get(Job, job_id)
                if job is not None:
                    job.status = "cancelled"
                    job.stage = "cancelled"
                    job.finished_at = utcnow()
                    session.commit()
                return
            except Exception as exc:
                logger.exception("job %s (%s) failed", job_id, job_type)
                session.rollback()
                job = session.get(Job, job_id)
                if job is not None:
                    job.status = "failed"
                    job.stage = "failed"
                    job.error = (str(exc).strip() or type(exc).__name__)[:500]
                    job.finished_at = utcnow()
                    session.commit()
                return

            job = session.get(Job, job_id)
            if job is not None and job.status != "cancelled":
                job.status = "done"
                job.progress = 1.0
                job.stage = "done"
                job.result_json = result or {}
                job.error = None
                job.finished_at = utcnow()
                session.commit()
        finally:
            session.close()

    def shutdown(self) -> None:
        self.queue.shutdown()
