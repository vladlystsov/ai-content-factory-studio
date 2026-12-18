from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import Field

from app.api.deps import AuthDep, PromoServiceDep
from app.contracts import ACFModel

router = APIRouter(prefix="/api", tags=["promo"])


class PromoGenerateRequest(ACFModel):
    platform: str = Field(default="reels", max_length=32)


@router.post("/tracks/{track_id}/promo/generate")
def generate_promo(
    track_id: str,
    auth: AuthDep,
    service: PromoServiceDep,
    payload: PromoGenerateRequest | None = None,
) -> dict[str, Any]:
    request = payload or PromoGenerateRequest()
    bundle = service.generate_promo(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
        platform=request.platform,
    )
    return {
        "promo": bundle.plan.model_dump(mode="json", by_alias=True),
        "path": bundle.path,
        "manifest": bundle.manifest.model_dump(mode="json"),
        "sync": bundle.sync.to_dict() if bundle.sync is not None else None,
        "meta": bundle.meta,
    }


@router.get("/tracks/{track_id}/promo")
def get_promo(
    track_id: str,
    auth: AuthDep,
    service: PromoServiceDep,
) -> dict[str, Any]:
    bundle = service.get_promo(
        user=auth.user,
        workspace=auth.workspace,
        track_id=track_id,
    )
    return {
        "promo": bundle.plan.model_dump(mode="json", by_alias=True),
        "path": bundle.path,
        "manifest": bundle.manifest.model_dump(mode="json"),
        "meta": bundle.meta,
    }
