from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.asset_routes import router as asset_router
from app.api.auth_routes import api_auth_router, auth_router
from app.api.errors import register_exception_handlers
from app.api.footage_routes import router as footage_router
from app.api.job_routes import router as job_router
from app.api.library_routes import router as library_router
from app.api.lyrics_routes import router as lyrics_router
from app.api.mcp_routes import router as mcp_router
from app.api.motion_routes import router as motion_router
from app.api.project_routes import router as project_router
from app.api.promo_routes import router as promo_router
from app.api.render_routes import router as render_router
from app.api.routes import router
from app.api.settings_routes import router as settings_router
from app.api.style_routes import router as style_router
from app.api.track_routes import router as track_router
from app.auth.google import GoogleOAuthClient
from app.config import Settings, get_settings
from app.db.base import Database
from app.db.migrate import run_migrations
from app.drive.client import DriveClient, GoogleDriveClient
from app.footage.handler import (
    make_analyze_footage_handler,
    make_plan_footage_handler,
    make_preview_proxy_handler,
)
from app.jobs.runtime import JobRuntime
from app.lyrics.handler import make_transcribe_lyrics_handler
from app.motion.handler import make_render_motion_overlay_handler
from app.paths import bundle_root
from app.pipeline.handler import make_quick_pipeline_handler
from app.render.handler import make_render_video_handler
from app.security.crypto import TokenCipher, load_or_create_key
from app.services.logs import setup_logging
from app.services.settings_store import apply_overrides
from app.tracks.handler import make_analyze_track_handler

ROOT_DIR = bundle_root()
WEB_DIST = ROOT_DIR / "web" / "dist"


def create_app(
    settings: Settings | None = None,
    *,
    oauth: GoogleOAuthClient | None = None,
    drive_factory: Callable[[str], DriveClient] | None = None,
    database: Database | None = None,
) -> FastAPI:
    app_settings = settings or get_settings()
    app_settings.workspace_root.mkdir(parents=True, exist_ok=True)
    setup_logging(app_settings)
    apply_overrides(app_settings)

    if database is not None:
        db = database
        db.create_all()
    else:
        run_migrations(app_settings.sqlalchemy_database_url)
        db = Database(app_settings.sqlalchemy_database_url)
    cipher = TokenCipher(load_or_create_key(app_settings))
    oauth_client = oauth or GoogleOAuthClient(app_settings)
    resolved_drive_factory: Callable[[str], DriveClient] = drive_factory or (
        lambda access_token: GoogleDriveClient.from_settings(access_token, app_settings)
    )

    job_runtime = JobRuntime(
        database=db,
        settings=app_settings,
        handlers={
            "analyze_track": make_analyze_track_handler(
                cipher=cipher,
                oauth=oauth_client,
                drive_factory=resolved_drive_factory,
            ),
            "analyze_footage": make_analyze_footage_handler(
                cipher=cipher,
                oauth=oauth_client,
                drive_factory=resolved_drive_factory,
            ),
            "plan_footage": make_plan_footage_handler(
                cipher=cipher,
                oauth=oauth_client,
                drive_factory=resolved_drive_factory,
            ),
            "preview_proxy": make_preview_proxy_handler(
                cipher=cipher,
                oauth=oauth_client,
                drive_factory=resolved_drive_factory,
            ),
            "transcribe_lyrics": make_transcribe_lyrics_handler(
                cipher=cipher,
                oauth=oauth_client,
                drive_factory=resolved_drive_factory,
            ),
            "render_video": make_render_video_handler(
                cipher=cipher,
                oauth=oauth_client,
                drive_factory=resolved_drive_factory,
            ),
            "render_motion_overlay": make_render_motion_overlay_handler(
                cipher=cipher,
                oauth=oauth_client,
                drive_factory=resolved_drive_factory,
            ),
            "quick_pipeline": make_quick_pipeline_handler(
                cipher=cipher,
                oauth=oauth_client,
                drive_factory=resolved_drive_factory,
            ),
        },
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            job_runtime.shutdown()
            db.dispose()

    app = FastAPI(
        title=app_settings.app_name,
        version=__version__,
        description="Local-first promo video workspace API",
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.database = db
    app.state.cipher = cipher
    app.state.oauth = oauth_client
    app.state.drive_factory = resolved_drive_factory
    app.state.job_runtime = job_runtime

    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    access_logger = logging.getLogger("acf.access")

    @app.middleware("http")
    async def _log_requests(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - started) * 1000
        # Only the path is logged (never query strings or headers) to avoid leaking tokens.
        access_logger.info(
            "%s %s -> %s (%.0f ms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response

    register_exception_handlers(app)
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(api_auth_router)
    app.include_router(settings_router)
    app.include_router(project_router)
    app.include_router(asset_router)
    app.include_router(track_router)
    app.include_router(lyrics_router)
    app.include_router(footage_router)
    app.include_router(style_router)
    app.include_router(render_router)
    app.include_router(promo_router)
    app.include_router(motion_router)
    app.include_router(mcp_router)
    app.include_router(library_router)
    app.include_router(job_router)
    app.dependency_overrides[get_settings] = lambda: app_settings

    if WEB_DIST.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")

    return app


app = create_app()
