from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.api.deps import (
    AuthDep,
    DatabaseDep,
    FootageServiceDep,
    JobRuntimeDep,
    LyricsServiceDep,
    ProjectServiceDep,
    PromoServiceDep,
    RenderServiceDep,
    SettingsDep,
    TrackServiceDep,
)
from app.db.models import Job, Project
from app.jobs.service import create_job, job_dict
from app.motion.service import MotionService

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


def _fresh_job_dict(database: Any, job_id: str) -> dict[str, Any]:
    """Re-read the job after submit so inline-executed jobs report their final state."""
    session = database.session_factory()
    try:
        job = session.get(Job, job_id)
        return job_dict(job) if job is not None else {}
    finally:
        session.close()

TOOLS: list[dict[str, Any]] = [
    {"name": "tracks.analyze.start", "description": "Start track analysis job", "inputSchema": {"type": "object", "properties": {"track_id": {"type": "string"}, "classifier": {"type": "string"}, "activate": {"type": "boolean"}}, "required": ["track_id"]}},
    {"name": "tracks.lyrics.transcribe.start", "description": "Start lyrics transcription job", "inputSchema": {"type": "object", "properties": {"track_id": {"type": "string"}, "provider": {"type": "string"}, "duration_limit_sec": {"type": "number"}, "text": {"type": "string"}}, "required": ["track_id"]}},
    {"name": "tracks.motion.build", "description": "Build and persist motion_input.json for a track", "inputSchema": {"type": "object", "properties": {"track_id": {"type": "string"}}, "required": ["track_id"]}},
    {"name": "tracks.motion.render_overlay", "description": "Start motion overlay render job", "inputSchema": {"type": "object", "properties": {"track_id": {"type": "string"}, "format": {"type": "string", "enum": ["webm", "mp4"]}, "attach_to_timeline": {"type": "boolean"}}, "required": ["track_id"]}},
    {"name": "tracks.footage.plan", "description": "Start footage planning job", "inputSchema": {"type": "object", "properties": {"track_id": {"type": "string"}, "mood": {"type": "string"}, "provider": {"type": "string"}, "max_segments": {"type": "integer"}, "segment_duration_sec": {"type": "number"}, "prefer_landscape": {"type": "boolean"}, "relevance_mode": {"type": "string"}, "allow_fallback_background": {"type": "boolean"}}, "required": ["track_id"]}},
    {"name": "tracks.render.start", "description": "Start full render job", "inputSchema": {"type": "object", "properties": {"track_id": {"type": "string"}, "quality": {"type": "string"}, "output_mode": {"type": "string", "enum": ["video_audio", "audio_only", "both"]}}, "required": ["track_id"]}},
    {"name": "tracks.render.export_drive", "description": "Export render result to connected Google Drive", "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}, "variant": {"type": "integer"}, "qa_strict": {"type": "boolean"}}, "required": ["job_id"]}},
    {"name": "tracks.pipeline.quick_create", "description": "One-command pipeline: lyrics (optional) -> footage plan -> render -> optional Drive export", "inputSchema": {"type": "object", "properties": {"track_id": {"type": "string"}, "transcribe": {"type": "boolean"}, "transcribe_provider": {"type": "string"}, "lyrics_text": {"type": "string"}, "background_mode": {"type": "string", "enum": ["auto", "mood", "footage"]}, "allow_fallback_background": {"type": "boolean"}, "duration_limit_sec": {"type": "number"}, "start_sec": {"type": "number"}, "start_mode": {"type": "string", "enum": ["start", "chorus", "auto"]}, "quality": {"type": "string"}, "output_mode": {"type": "string", "enum": ["video_audio", "audio_only", "both"]}, "render": {"type": "boolean"}, "export_drive": {"type": "boolean"}, "qa_strict": {"type": "boolean"}}, "required": ["track_id"]}},
    {"name": "jobs.get", "description": "Get job status/result", "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]}},
]


@router.get("/tools")
def list_tools() -> dict[str, Any]:
    return {"tools": TOOLS}


@router.post("/rpc")
def mcp_rpc(
    body: dict[str, Any],
    auth: AuthDep,
    settings: SettingsDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
    lyrics: LyricsServiceDep,
    promo: PromoServiceDep,
    footage: FootageServiceDep,
    render: RenderServiceDep,
    database: DatabaseDep,
    runtime: JobRuntimeDep,
) -> dict[str, Any]:
    req_id = body.get("id")
    method = body.get("method")
    params = body.get("params") if isinstance(body.get("params"), dict) else {}

    def ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def err(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    try:
        if method == "tools/list":
            return ok({"tools": TOOLS})

        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}

            if name == "tracks.analyze.start":
                track, project = tracks.get_track(auth.workspace, str(arguments["track_id"]))
                job = tracks.start_analysis(project=project, track=track, classifier=arguments.get("classifier"), activate=bool(arguments.get("activate", True)))
                return ok({"content": [{"type": "json", "json": {"job": _fresh_job_dict(database, job.id), "job_id": job.id}}]})

            if name == "tracks.lyrics.transcribe.start":
                track, project = tracks.get_track(auth.workspace, str(arguments["track_id"]))
                session = database.session_factory()
                try:
                    job = create_job(session, job_type="transcribe_lyrics", project_id=project.id, payload={"track_id": track.id, "provider": arguments.get("provider"), "duration_limit_sec": arguments.get("duration_limit_sec"), "text": arguments.get("text")})
                    job_id = job.id
                finally:
                    session.close()
                runtime.submit(job_id, "transcribe_lyrics")
                return ok({"content": [{"type": "json", "json": {"job": _fresh_job_dict(database, job_id), "job_id": job_id}}]})

            if name == "tracks.motion.build":
                svc = MotionService(db=projects.db, settings=settings, projects=projects, tracks=tracks, lyrics=lyrics, promo=promo)
                motion, rel = svc.build_and_save_input(workspace=auth.workspace, user=auth.user, track_id=str(arguments["track_id"]))
                return ok({"content": [{"type": "json", "json": {"path": rel, "motion_input": motion.model_dump(mode="json")}}]})

            if name == "tracks.motion.render_overlay":
                track, project = tracks.get_track(auth.workspace, str(arguments["track_id"]))
                session = database.session_factory()
                try:
                    job = create_job(session, job_type="render_motion_overlay", project_id=project.id, payload={"track_id": track.id, "format": str(arguments.get("format") or "webm"), "attach_to_timeline": bool(arguments.get("attach_to_timeline", False))})
                    job_id = job.id
                finally:
                    session.close()
                runtime.submit(job_id, "render_motion_overlay")
                return ok({"content": [{"type": "json", "json": {"job": _fresh_job_dict(database, job_id), "job_id": job_id}}]})

            if name == "tracks.footage.plan":
                track_id = str(arguments["track_id"])
                track, project = tracks.get_track(auth.workspace, track_id)
                session = database.session_factory()
                try:
                    job = create_job(session, job_type="plan_footage", project_id=project.id, payload={
                        "track_id": track.id,
                        "mood": arguments.get("mood"),
                        "provider": arguments.get("provider"),
                        "max_segments": arguments.get("max_segments"),
                        "segment_duration_sec": arguments.get("segment_duration_sec"),
                        "prefer_landscape": bool(arguments.get("prefer_landscape", True)),
                        "relevance_mode": arguments.get("relevance_mode"),
                        "allow_fallback_background": bool(arguments.get("allow_fallback_background", False)),
                    })
                    job_id = job.id
                finally:
                    session.close()
                runtime.submit(job_id, "plan_footage")
                return ok({"content": [{"type": "json", "json": {"job": _fresh_job_dict(database, job_id), "job_id": job_id}}]})

            if name == "tracks.render.start":
                track_id = str(arguments["track_id"])
                track, project = tracks.get_track(auth.workspace, track_id)
                session = database.session_factory()
                try:
                    job = create_job(session, job_type="render_video", project_id=project.id, payload={"track_id": track.id, "quality": str(arguments.get("quality") or "preview"), "output_mode": str(arguments.get("output_mode") or "video_audio")})
                    job_id = job.id
                finally:
                    session.close()
                runtime.submit(job_id, "render_video")
                return ok({"content": [{"type": "json", "json": {"job": _fresh_job_dict(database, job_id), "job_id": job_id}}]})

            if name == "tracks.render.export_drive":
                result = render.export_to_drive(
                    user=auth.user,
                    workspace=auth.workspace,
                    job_id=str(arguments["job_id"]),
                    variant=int(arguments.get("variant") or 1),
                    qa_strict=bool(arguments.get("qa_strict", False)),
                )
                return ok({"content": [{"type": "json", "json": result}]})

            if name == "tracks.pipeline.quick_create":
                track, project = tracks.get_track(auth.workspace, str(arguments["track_id"]))
                session = database.session_factory()
                try:
                    job = create_job(
                        session,
                        job_type="quick_pipeline",
                        project_id=project.id,
                        payload={
                            "track_id": track.id,
                            "transcribe": bool(arguments.get("transcribe", True)),
                            "transcribe_provider": arguments.get("transcribe_provider"),
                            "lyrics_text": arguments.get("lyrics_text"),
                            "background_mode": arguments.get("background_mode", "mood"),
                            "allow_fallback_background": bool(arguments.get("allow_fallback_background", True)),
                            "duration_limit_sec": arguments.get("duration_limit_sec"),
                            "start_sec": arguments.get("start_sec"),
                            "start_mode": arguments.get("start_mode", "start"),
                            "quality": arguments.get("quality", "preview"),
                            "output_mode": arguments.get("output_mode", "video_audio"),
                            "render": bool(arguments.get("render", True)),
                            "export_drive": bool(arguments.get("export_drive", False)),
                            "qa_strict": bool(arguments.get("qa_strict", False)),
                        },
                    )
                    job_id = job.id
                finally:
                    session.close()
                runtime.submit(job_id, "quick_pipeline")
                return ok({"content": [{"type": "json", "json": {"job": _fresh_job_dict(database, job_id), "job_id": job_id}}]})

            if name == "jobs.get":
                session = database.session_factory()
                try:
                    job = session.get(Job, str(arguments["job_id"]))
                    if job is None:
                        return err(404, "Job not found")
                    project = session.get(Project, job.project_id)
                    if project is None or project.workspace_id != auth.workspace.id:
                        return err(404, "Job not found")
                    return ok({"content": [{"type": "json", "json": {"job": job_dict(job)}}]})
                finally:
                    session.close()

            return err(-32601, f"Unknown tool: {name}")

        return err(-32601, f"Unknown method: {method}")
    except KeyError as exc:
        return err(-32602, f"Missing argument: {exc}")
    except Exception as exc:
        return err(-32000, str(exc))
