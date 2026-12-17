from __future__ import annotations

from typing import Any

from fastapi import APIRouter, status
from pydantic import Field

from app.api.deps import AuthDep, ProjectServiceDep
from app.contracts import ACFModel, ProjectSettings
from app.db.models import Project
from app.projects.service import ProjectService, project_summary

router = APIRouter(prefix="/api", tags=["projects"])


class ProjectCreateRequest(ACFModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=64)
    settings: ProjectSettings | None = None


class ProjectUpdateRequest(ACFModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    settings: dict[str, Any] | None = None


def _summary_for(service: ProjectService, user_id: str, project: Project) -> dict[str, Any]:
    return project_summary(project, local_bytes=service.local_bytes(user_id, project.id))


@router.get("/projects")
def list_projects(auth: AuthDep, service: ProjectServiceDep) -> dict[str, Any]:
    return {"projects": service.summary_items(auth.user, auth.workspace)}


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateRequest,
    auth: AuthDep,
    service: ProjectServiceDep,
) -> dict[str, Any]:
    project, outcome = service.create_project(
        user=auth.user,
        workspace=auth.workspace,
        name=payload.name,
        slug=payload.slug,
        settings=payload.settings,
    )
    return {
        "project": _summary_for(service, auth.user.id, project),
        "sync": outcome.to_dict(),
    }


@router.get("/projects/{project_id}")
def get_project(
    project_id: str,
    auth: AuthDep,
    service: ProjectServiceDep,
) -> dict[str, Any]:
    project = service.get_project(auth.workspace, project_id)
    return service.project_detail_payload(auth.user, project)


@router.patch("/projects/{project_id}")
def update_project(
    project_id: str,
    payload: ProjectUpdateRequest,
    auth: AuthDep,
    service: ProjectServiceDep,
) -> dict[str, Any]:
    project = service.get_project(auth.workspace, project_id)
    outcome, manifest = service.update_project(
        user=auth.user,
        workspace=auth.workspace,
        project=project,
        name=payload.name,
        settings_fields=payload.settings,
    )
    return {
        "project": _summary_for(service, auth.user.id, project),
        "manifest": manifest.model_dump(mode="json"),
        "sync": outcome.to_dict() if outcome is not None else None,
    }


@router.delete("/projects/{project_id}")
def delete_project(
    project_id: str,
    auth: AuthDep,
    service: ProjectServiceDep,
) -> dict[str, Any]:
    service.delete_project(auth.workspace, project_id)
    return {"deleted": True, "project_id": project_id}


@router.post("/projects/{project_id}/sync")
def sync_project(
    project_id: str,
    auth: AuthDep,
    service: ProjectServiceDep,
) -> dict[str, Any]:
    project = service.get_project(auth.workspace, project_id)
    outcome = service.sync_project(user=auth.user, workspace=auth.workspace, project=project)
    return {
        "project": _summary_for(service, auth.user.id, project),
        "sync": outcome.to_dict(),
    }


@router.post("/drive/refresh")
def refresh_drive(auth: AuthDep, service: ProjectServiceDep) -> dict[str, Any]:
    return service.refresh_from_drive(user=auth.user, workspace=auth.workspace)


@router.get("/storage")
def storage(auth: AuthDep, service: ProjectServiceDep) -> dict[str, Any]:
    return service.storage_overview(user=auth.user, workspace=auth.workspace)


@router.get("/projects/{project_id}/storage")
def project_storage(
    project_id: str,
    auth: AuthDep,
    service: ProjectServiceDep,
) -> dict[str, Any]:
    project = service.get_project(auth.workspace, project_id)
    return service.project_storage(user=auth.user, project=project)
