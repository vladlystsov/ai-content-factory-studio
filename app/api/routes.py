from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app import __version__
from app.config import Settings, get_settings
from app.contracts import SCHEMA_VERSION
from app.services.diagnostics import run_diagnostics

router = APIRouter(prefix="/api")
SettingsDep = Annotated[Settings, Depends(get_settings)]


@router.get("/health")
def health(settings: SettingsDep) -> dict:
    return {
        "status": "ok",
        "name": settings.app_name,
        "version": __version__,
        "schema_version": SCHEMA_VERSION,
        "env": settings.env,
    }


@router.get("/diagnostics")
def diagnostics(settings: SettingsDep) -> dict:
    return run_diagnostics(settings)


@router.get("/meta")
def meta(settings: SettingsDep) -> dict:
    return {
        "name": settings.app_name,
        "version": __version__,
        "schema_version": SCHEMA_VERSION,
        "milestone": "M0",
        "milestones": [
            {"id": "M0", "title": "Foundations", "status": "in_progress"},
            {"id": "M1", "title": "Auth + Drive + Projects", "status": "planned"},
            {"id": "M2", "title": "Import + Analysis", "status": "planned"},
            {"id": "M3", "title": "LRC Studio", "status": "planned"},
            {"id": "M4", "title": "Footage + Style + EDL", "status": "planned"},
            {"id": "M5", "title": "Render + QA + Promo", "status": "planned"},
            {"id": "M6", "title": "Packaging + Onboarding", "status": "planned"},
        ],
    }
