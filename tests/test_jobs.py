from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from app.jobs.service import create_job
from tests.helpers import fake_client

FIXTURES = Path(__file__).parent / "fixtures"


def _setup_project_with_track(client: Any) -> tuple[str, str, str]:
    assert client.post("/api/auth/local").status_code == 200
    project_id = client.post("/api/projects", json={"name": "Jobs"}).json()["project"]["id"]
    wav = (FIXTURES / "clicks.wav").read_bytes()
    audio = client.post(
        f"/api/projects/{project_id}/assets",
        files={"file": ("clicks.wav", wav, "audio/wav")},
    ).json()["asset"]
    track = client.post(
        f"/api/projects/{project_id}/tracks", json={"asset_id": audio["id"]}
    ).json()["track"]
    return project_id, audio["id"], track["id"]


def _parse_sse(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in text.splitlines():
        if line.startswith("data: "):
            events.append(json.loads(line[len("data: ") :]))
    return events


def test_jobs_endpoints_for_inline_analysis(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        project_id, _audio_id, track_id = _setup_project_with_track(client)
        started = client.post(f"/api/tracks/{track_id}/analyze", json={})
        assert started.status_code == 202
        job = started.json()["job"]
        job_id = job["id"]
        assert started.json()["job_id"] == job_id
        assert job["status"] == "done"
        assert job["project_id"] == project_id
        assert job["payload"]["track_id"] == track_id
        assert job["cancel_requested"] is False
        assert job["started_at"] and job["finished_at"]
        assert job["created_at"]

        detail = client.get(f"/api/jobs/{job_id}")
        assert detail.status_code == 200
        assert detail.json()["job"]["id"] == job_id

        listed = client.get(f"/api/projects/{project_id}/jobs")
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()["jobs"]] == [job_id]
        active = client.get(f"/api/projects/{project_id}/jobs", params={"active_only": True})
        assert active.status_code == 200
        assert active.json()["jobs"] == []

        assert client.get("/api/jobs/missing").status_code == 404
        assert client.get("/api/jobs/missing").json()["detail"]["code"] == "job_not_found"
        assert client.post("/api/jobs/missing/cancel").status_code == 404
        assert client.get("/api/projects/missing/jobs").status_code == 404

        events = client.get(f"/api/jobs/{job_id}/events")
        assert events.status_code == 200
        assert events.headers["content-type"].startswith("text/event-stream")
        parsed = _parse_sse(events.text)
        assert parsed and parsed[-1]["id"] == job_id
        assert parsed[-1]["status"] == "done"
        assert parsed[-1]["result"]["track_id"] == track_id


def test_cancel_queued_and_finished_jobs_via_api(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        project_id, _audio_id, track_id = _setup_project_with_track(client)
        done_job = client.post(f"/api/tracks/{track_id}/analyze", json={}).json()["job"]
        finished_cancel = client.post(f"/api/jobs/{done_job['id']}/cancel")
        assert finished_cancel.status_code == 200
        assert finished_cancel.json()["job"]["status"] == "done"
        assert finished_cancel.json()["job"]["cancel_requested"] is False

        with client.app.state.database.session_factory() as session:
            queued = create_job(
                session, job_type="analyze_track", project_id=project_id, payload={"track_id": "x"}
            )
            queued_id = queued.id

        cancelled = client.post(f"/api/jobs/{queued_id}/cancel")
        assert cancelled.status_code == 200
        body = cancelled.json()["job"]
        assert body["status"] == "cancelled"
        assert body["stage"] == "cancelled"
        assert body["cancel_requested"] is True
        assert body["finished_at"] is not None

        again = client.post(f"/api/jobs/{queued_id}/cancel")
        assert again.status_code == 200
        assert again.json()["job"]["status"] == "cancelled"

        events = client.get(f"/api/jobs/{queued_id}/events")
        parsed = _parse_sse(events.text)
        assert parsed and parsed[-1]["status"] == "cancelled"


def test_local_queue_runs_analysis_in_background_and_dedupes_active_job(
    tmp_path: Path,
) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=False, job_poll_interval=0.01) as (
        client,
        _oauth,
        _drive,
    ):
        project_id, _audio_id, track_id = _setup_project_with_track(client)
        runtime = client.app.state.job_runtime

        first = client.post(f"/api/tracks/{track_id}/analyze", json={})
        assert first.status_code == 202, first.text
        first_job = first.json()["job"]
        assert first_job["status"] in ("queued", "running", "done")
        assert first_job["id"] == first.json()["job_id"]

        second = client.post(f"/api/tracks/{track_id}/analyze", json={})
        assert second.status_code == 202
        assert second.json()["job"]["id"] == first_job["id"]

        track_list = client.get(f"/api/projects/{project_id}/tracks").json()
        # Depending on timing the job is either active or already finished by now.
        if track_list["tracks"][0]["active_job"] is not None:
            assert track_list["tracks"][0]["active_job"]["id"] == first_job["id"]

        assert runtime.queue.wait_idle(timeout=60)

        deadline = time.monotonic() + 10
        job: dict[str, Any] = {}
        while time.monotonic() < deadline:
            job = client.get(f"/api/jobs/{first_job['id']}").json()["job"]
            if job["status"] in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        assert job["status"] == "done", job
        assert job["progress"] == 1.0
        assert job["stage"] == "done"
        assert job["result"]["track_id"] == track_id
        analysis = client.get(f"/api/tracks/{track_id}/analysis")
        assert analysis.status_code == 200
        project = client.get(f"/api/projects/{project_id}").json()["project"]
        assert project["status"] == "ready"

        # Only one job was created for the two analyze calls.
        jobs = client.get(f"/api/projects/{project_id}/jobs").json()["jobs"]
        assert [item["id"] for item in jobs] == [first_job["id"]]

        events = client.get(f"/api/jobs/{first_job['id']}/events")
        assert events.status_code == 200
        parsed = _parse_sse(events.text)
        assert parsed[-1]["status"] == "done"


def test_job_runtime_cancel_in_flight_and_failure(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=False, job_poll_interval=0.01) as (
        client,
        _oauth,
        _drive,
    ):
        assert client.post("/api/auth/local").status_code == 200
        project_id = client.post("/api/projects", json={"name": "Runtime"}).json()["project"]["id"]
        runtime = client.app.state.job_runtime

        with pytest.raises(ValueError):
            runtime.submit("job-id", "unknown-type")

        started = threading.Event()
        release = threading.Event()

        def blocking_handler(ctx: Any) -> dict[str, Any]:
            ctx.progress("working", 0.5)
            started.set()
            release.wait(timeout=5)
            ctx.check_cancelled()
            return {"ok": True}

        runtime.handlers["test_blocking"] = blocking_handler
        with client.app.state.database.session_factory() as session:
            job = create_job(
                session, job_type="test_blocking", project_id=project_id, payload={}
            )
            job_id = job.id
        runtime.submit(job_id, "test_blocking")
        assert started.wait(timeout=5)
        running = client.get(f"/api/jobs/{job_id}").json()["job"]
        assert running["status"] == "running"
        assert running["stage"] == "working"
        assert running["progress"] == 0.5

        cancel = client.post(f"/api/jobs/{job_id}/cancel")
        assert cancel.status_code == 200
        assert cancel.json()["job"]["status"] == "running"
        assert cancel.json()["job"]["cancel_requested"] is True
        release.set()
        assert runtime.queue.wait_idle(timeout=10)
        final = client.get(f"/api/jobs/{job_id}").json()["job"]
        assert final["status"] == "cancelled"
        assert final["stage"] == "cancelled"
        assert final["result"] is None

        def failing_handler(ctx: Any) -> dict[str, Any]:
            ctx.progress("working", 0.25)
            raise RuntimeError("boom")

        runtime.handlers["test_failing"] = failing_handler
        with client.app.state.database.session_factory() as session:
            job = create_job(session, job_type="test_failing", project_id=project_id, payload={})
            failing_id = job.id
        runtime.submit(failing_id, "test_failing")
        assert runtime.queue.wait_idle(timeout=10)
        failed = client.get(f"/api/jobs/{failing_id}").json()["job"]
        assert failed["status"] == "failed"
        assert failed["stage"] == "failed"
        assert failed["error"] == "boom"
        assert failed["finished_at"] is not None

        def progress_handler(ctx: Any) -> dict[str, Any]:
            ctx.progress("step-1", 0.5)
            ctx.progress("step-2", 0.9)
            return {"value": 42}

        runtime.handlers["test_progress"] = progress_handler
        with client.app.state.database.session_factory() as session:
            job = create_job(session, job_type="test_progress", project_id=project_id, payload={})
            progress_id = job.id
        runtime.submit(progress_id, "test_progress")
        assert runtime.queue.wait_idle(timeout=10)
        events = client.get(f"/api/jobs/{progress_id}/events")
        parsed = _parse_sse(events.text)
        assert parsed
        assert parsed[-1]["status"] == "done"
        assert parsed[-1]["result"] == {"value": 42}
        assert parsed[-1]["stage"] == "done"


def test_jobs_require_auth(tmp_path: Path) -> None:
    with fake_client(tmp_path / "ws", jobs_inline=True) as (client, _oauth, _drive):
        assert client.get("/api/jobs/any").status_code == 401
        assert client.post("/api/jobs/any/cancel").status_code == 401
        assert client.get("/api/jobs/any/events").status_code == 401
        assert client.get("/api/projects/any/jobs").status_code == 401
        assert client.post("/api/tracks/any/analyze", json={}).status_code == 401
        assert client.patch("/api/tracks/any", json={"bpm": 100}).status_code == 401
        assert client.post("/api/projects/any/tracks", json={"asset_id": "x"}).status_code == 401
        assert client.get("/api/projects/any/tracks").status_code == 401
        assert client.get("/api/projects/any/assets").status_code == 401
        assert client.delete("/api/assets/any").status_code == 401
        assert client.get("/api/tracks/any/analysis").status_code == 401
        assert client.get("/api/tracks/any").status_code == 401
