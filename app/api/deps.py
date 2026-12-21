from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.assets.library import LibraryService
from app.assets.service import AssetService
from app.auth.google import GoogleOAuthClient
from app.auth.service import AuthService, get_or_create_workspace
from app.config import Settings
from app.db.base import Database
from app.db.models import User, UserSession, Workspace
from app.drive.client import DriveClient
from app.drive.service import DriveService
from app.footage.service import FootageService
from app.jobs.runtime import JobRuntime
from app.lyrics.service import LyricsService
from app.projects.service import ProjectService
from app.promo.service import PromoService
from app.render.service import RenderService
from app.security.crypto import TokenCipher
from app.styles.service import StyleService
from app.tracks.service import TrackService
from app.utils.device import resolve_device_id

DriveFactory = Callable[[str], DriveClient]


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_database(request: Request) -> Database:
    return request.app.state.database


def get_db(
    database: Annotated[Database, Depends(get_database)],
) -> Iterator[Session]:
    session = database.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_cipher(request: Request) -> TokenCipher:
    return request.app.state.cipher


def get_oauth(request: Request) -> GoogleOAuthClient:
    return request.app.state.oauth


def get_drive_factory(request: Request) -> DriveFactory:
    return request.app.state.drive_factory


def get_job_runtime(request: Request) -> JobRuntime:
    return request.app.state.job_runtime


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DatabaseDep = Annotated[Database, Depends(get_database)]
DbDep = Annotated[Session, Depends(get_db)]
JobRuntimeDep = Annotated[JobRuntime, Depends(get_job_runtime)]
CipherDep = Annotated[TokenCipher, Depends(get_cipher)]
OAuthDep = Annotated[GoogleOAuthClient, Depends(get_oauth)]
DriveFactoryDep = Annotated[DriveFactory, Depends(get_drive_factory)]


def get_auth_service(
    settings: SettingsDep,
    db: DbDep,
    cipher: CipherDep,
    oauth: OAuthDep,
) -> AuthService:
    return AuthService(db=db, settings=settings, cipher=cipher, oauth=oauth)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_drive_service(
    settings: SettingsDep,
    db: DbDep,
    cipher: CipherDep,
    oauth: OAuthDep,
    drive_factory: DriveFactoryDep,
) -> DriveService:
    return DriveService(
        db=db,
        settings=settings,
        cipher=cipher,
        oauth=oauth,
        drive_factory=drive_factory,
    )


DriveServiceDep = Annotated[DriveService, Depends(get_drive_service)]


def get_project_service(
    settings: SettingsDep,
    db: DbDep,
    drive: DriveServiceDep,
) -> ProjectService:
    return ProjectService(
        db=db,
        settings=settings,
        device_id=resolve_device_id(settings),
        drive=drive,
    )


ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]


def get_asset_service(
    settings: SettingsDep,
    db: DbDep,
    projects: ProjectServiceDep,
) -> AssetService:
    return AssetService(db=db, settings=settings, projects=projects)


AssetServiceDep = Annotated[AssetService, Depends(get_asset_service)]


def get_track_service(
    settings: SettingsDep,
    db: DbDep,
    projects: ProjectServiceDep,
    runtime: JobRuntimeDep,
) -> TrackService:
    return TrackService(db=db, settings=settings, projects=projects, runtime=runtime)


TrackServiceDep = Annotated[TrackService, Depends(get_track_service)]


def get_lyrics_service(
    settings: SettingsDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
) -> LyricsService:
    return LyricsService(settings=settings, projects=projects, tracks=tracks)


LyricsServiceDep = Annotated[LyricsService, Depends(get_lyrics_service)]


def get_footage_service(
    settings: SettingsDep,
    db: DbDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
    runtime: JobRuntimeDep,
) -> FootageService:
    return FootageService(
        db=db,
        settings=settings,
        projects=projects,
        tracks=tracks,
        runtime=runtime,
    )


FootageServiceDep = Annotated[FootageService, Depends(get_footage_service)]


def get_style_service(settings: SettingsDep) -> StyleService:
    return StyleService(settings=settings)


StyleServiceDep = Annotated[StyleService, Depends(get_style_service)]


def get_library_service(settings: SettingsDep) -> LibraryService:
    return LibraryService(settings=settings)


LibraryServiceDep = Annotated[LibraryService, Depends(get_library_service)]


def get_render_service(
    settings: SettingsDep,
    db: DbDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
    footage: FootageServiceDep,
    runtime: JobRuntimeDep,
) -> RenderService:
    return RenderService(
        db=db,
        settings=settings,
        projects=projects,
        tracks=tracks,
        footage=footage,
        runtime=runtime,
    )


RenderServiceDep = Annotated[RenderService, Depends(get_render_service)]


def get_promo_service(
    settings: SettingsDep,
    db: DbDep,
    projects: ProjectServiceDep,
    tracks: TrackServiceDep,
) -> PromoService:
    return PromoService(db=db, settings=settings, projects=projects, tracks=tracks)


PromoServiceDep = Annotated[PromoService, Depends(get_promo_service)]


@dataclass(frozen=True)
class AuthContext:
    user: User
    workspace: Workspace
    session: UserSession


def get_optional_auth(
    request: Request,
    settings: SettingsDep,
    db: DbDep,
    auth: AuthServiceDep,
) -> AuthContext | None:
    raw_token = request.cookies.get(settings.session_cookie_name)
    session_row = auth.resolve_session(raw_token)
    if session_row is None:
        return None
    user = db.get(User, session_row.user_id)
    if user is None:
        return None
    workspace = get_or_create_workspace(db, user)
    db.commit()
    return AuthContext(user=user, workspace=workspace, session=session_row)


OptionalAuthDep = Annotated[AuthContext | None, Depends(get_optional_auth)]


def require_auth(auth: OptionalAuthDep) -> AuthContext:
    if auth is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "auth_required", "message": "Требуется вход"},
        )
    return auth


AuthDep = Annotated[AuthContext, Depends(require_auth)]
