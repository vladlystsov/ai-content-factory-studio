from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contracts import JobStatus
from app.db.models import Job, Project, Workspace
from app.utils.time import iso_utc, utcnow

TERMINAL_STATUSES = {
    JobStatus.DONE.value,
    JobStatus.FAILED.value,
    JobStatus.CANCELLED.value,
}


class JobNotFound(LookupError):
    pass


class JobValidationError(ValueError):
    pass


def job_dict(job: Job) -> dict[str, Any]:
    return {
        "id": job.id,
        "type": job.type,
        "project_id": job.project_id,
        "status": job.status,
        "progress": job.progress,
        "stage": job.stage,
        "result": job.result_json,
        "error": job.error,
        "cancel_requested": job.cancel_requested,
        "payload": job.payload_json or {},
        "created_at": iso_utc(job.created_at),
        "started_at": iso_utc(job.started_at) if job.started_at else None,
        "finished_at": iso_utc(job.finished_at) if job.finished_at else None,
    }


def create_job(
    db: Session,
    *,
    job_type: str,
    project_id: str,
    payload: dict[str, Any] | None = None,
) -> Job:
    job = Job(
        type=job_type,
        project_id=project_id,
        payload_json=dict(payload or {}),
        status=JobStatus.QUEUED.value,
        progress=0.0,
        stage="queued",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_job_for_workspace(db: Session, workspace: Workspace, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise JobNotFound(job_id)
    project = db.get(Project, job.project_id)
    if (
        project is None
        or project.workspace_id != workspace.id
        or project.deleted_at is not None
    ):
        raise JobNotFound(job_id)
    return job


def list_project_jobs(
    db: Session,
    project_id: str,
    *,
    limit: int = 20,
    active_only: bool = False,
) -> list[Job]:
    query = select(Job).where(Job.project_id == project_id)
    if active_only:
        query = query.where(Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]))
    query = query.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit)
    return list(db.scalars(query))


def active_job_for_track(db: Session, project_id: str, track_id: str) -> Job | None:
    rows = db.scalars(
        select(Job)
        .where(
            Job.project_id == project_id,
            Job.type == "analyze_track",
            Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
        )
        .order_by(Job.created_at.asc(), Job.id.asc())
    )
    for job in rows:
        payload = job.payload_json or {}
        if str(payload.get("track_id") or "") == track_id:
            return job
    return None


def active_jobs_by_track(db: Session, project_id: str) -> dict[str, Job]:
    rows = db.scalars(
        select(Job)
        .where(
            Job.project_id == project_id,
            Job.type == "analyze_track",
            Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
        )
        .order_by(Job.created_at.asc(), Job.id.asc())
    )
    result: dict[str, Job] = {}
    for job in rows:
        track_id = str((job.payload_json or {}).get("track_id") or "")
        if track_id and track_id not in result:
            result[track_id] = job
    return result


def cancel_job(db: Session, job: Job) -> Job:
    if job.status in TERMINAL_STATUSES:
        return job
    job.cancel_requested = True
    now = utcnow()
    if job.status == JobStatus.QUEUED.value:
        job.status = JobStatus.CANCELLED.value
        job.stage = "cancelled"
        job.finished_at = now
    db.commit()
    db.refresh(job)
    return job
