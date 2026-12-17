from __future__ import annotations

from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.auth_routes import api_auth_router, auth_router
from app.api.errors import register_exception_handlers
from app.api.project_routes import router as project_router
from app.api.routes import router
from app.auth.google import GoogleOAuthClient
from app.config import Settings, get_settings
from app.db.base import Database
from app.db.migrate import run_migrations
from app.drive.client import DriveClient, GoogleDriveClient
from app.security.crypto import TokenCipher, load_or_create_key

ROOT_DIR = Path(__file__).resolve().parent.parent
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

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(api_auth_router)
    app.include_router(project_router)
    app.dependency_overrides[get_settings] = lambda: app_settings

    if WEB_DIST.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")

    return app


app = create_app()
