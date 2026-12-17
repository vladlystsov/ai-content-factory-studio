from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from app.api.deps import AuthDep, DatabaseDep, DbDep, ProjectServiceDep, SettingsDep
from app.db.models import Job
from app.jobs.service import (
    TERMINAL_STATUSES,
    cancel_job,
    get_job_for_workspace,
    job_dict,
    list_project_jobs,
)

router = APIRouter(prefix="/api", tags=["jobs"])


@router.get("/projects/{project_id}/jobs")
def list_jobs(
    project_id: str,
    auth: AuthDep,
    service: ProjectServiceDep,
    db: DbDep,
    limit: int = Query(default=20, ge=1, le=100),
    active_only: bool = Query(default=False),
) -> dict[str, Any]:
    project = service.get_project(auth.workspace, project_id)
    jobs = list_project_jobs(db, project.id, limit=limit, active_only=active_only)
    return {"jobs": [job_dict(job) for job in jobs]}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, auth: AuthDep, db: DbDep) -> dict[str, Any]:
    job = get_job_for_workspace(db, auth.workspace, job_id)
    return {"job": job_dict(job)}


@router.post("/jobs/{job_id}/cancel")
def cancel_job_route(job_id: str, auth: AuthDep, db: DbDep) -> dict[str, Any]:
    job = get_job_for_workspace(db, auth.workspace, job_id)
    job = cancel_job(db, job)
    return {"job": job_dict(job)}


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: str,
    request: Request,
    auth: AuthDep,
    db: DbDep,
    database: DatabaseDep,
    settings: SettingsDep,
) -> StreamingResponse:
    job = get_job_for_workspace(db, auth.workspace, job_id)
    project_id = job.project_id
    interval = max(0.01, settings.job_poll_interval)

    async def event_stream() -> AsyncIterator[str]:
        last_payload: dict[str, Any] | None = None
        idle_ticks = 0
        heartbeat_every = max(1, int(10.0 / interval))
        while True:
            session = database.session_factory()
            try:
                row = session.get(Job, job_id)
                if row is None or row.project_id != project_id:
                    break
                payload = job_dict(row)
            finally:
                session.close()

            if payload != last_payload:
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                last_payload = payload
                idle_ticks = 0
            else:
                idle_ticks += 1
                if idle_ticks >= heartbeat_every:
                    yield ": keep-alive\n\n"
                    idle_ticks = 0

            if payload["status"] in TERMINAL_STATUSES:
                break
            if await request.is_disconnected():
                break
            await asyncio.sleep(interval)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
