from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException

from backend.app.api.deps import AuthContext, get_current_user
from backend.app.api.deps import activity_actor_metadata
from backend.app.database import (
    create_sample_group,
    create_loose_project,
    create_project,
    delete_project_for_user,
    delete_sample_group_for_user,
    get_conn,
    get_document,
    get_app_user,
    get_document_by_id,
    get_project_for_user,
    list_sample_groups_for_user,
    list_projects_for_user,
    may_delete_project,
)
from backend.app.database import log_user_activity_safely
from backend.app.models import ProjectCreate, ProjectOut, SampleGroupCreate, SampleGroupOut


router = APIRouter(prefix="/api/projects", tags=["projects"])

PROJECT_DELETE_NOT_ALLOWED = (
    "Alleen wie het project heeft aangemaakt of de eigenaar van de organisatie kan het verwijderen."
)


@router.get("", response_model=list[ProjectOut])
def list_projects(current_user: AuthContext = Depends(get_current_user)) -> list[ProjectOut]:
    with get_conn() as conn:
        scope_user_id = current_user.acting_user_id or current_user.user_id
        projects = list_projects_for_user(
            conn,
            user_id=scope_user_id,
            is_admin=current_user.is_admin and not current_user.acting_user_id,
        )
        account = get_app_user(conn, scope_user_id)
        return [
            ProjectOut(**project, can_delete=current_user.is_admin or may_delete_project(project, account))
            for project in projects
        ]


@router.get("/sample-groups", response_model=list[SampleGroupOut])
def list_project_sample_groups(
    current_user: AuthContext = Depends(get_current_user),
) -> list[SampleGroupOut]:
    with get_conn() as conn:
        scope_user_id = current_user.acting_user_id or current_user.user_id
        groups = list_sample_groups_for_user(
            conn,
            user_id=scope_user_id,
            is_admin=current_user.is_admin and not current_user.acting_user_id,
        )
        return [SampleGroupOut(**group) for group in groups]


@router.post("/sample-groups", response_model=SampleGroupOut)
def create_project_sample_group(
    payload: SampleGroupCreate,
    current_user: AuthContext = Depends(get_current_user),
) -> SampleGroupOut:
    scope_user_id = current_user.acting_user_id or current_user.user_id
    project_id = str(payload.project_id or "").strip()
    if not project_id:
        raise HTTPException(status_code=400, detail="Kies eerst een project.")

    with get_conn() as conn:
        project = get_project_for_user(
            conn,
            user_id=scope_user_id,
            project_id=project_id,
            is_admin=current_user.is_admin and not current_user.acting_user_id,
        )
        if not project:
            raise HTTPException(status_code=404, detail="Project niet gevonden.")
        try:
            group = create_sample_group(
                conn,
                user_id=scope_user_id,
                project_id=project_id,
                name=payload.name,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return SampleGroupOut(**group)


@router.delete("/sample-groups/{sample_group_id}", status_code=204)
def delete_project_sample_group(
    sample_group_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> None:
    scope_user_id = current_user.acting_user_id or current_user.user_id
    with get_conn() as conn:
        deleted = delete_sample_group_for_user(
            conn,
            user_id=scope_user_id,
            sample_group_id=sample_group_id,
            is_admin=current_user.is_admin and not current_user.acting_user_id,
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="Steekproef niet gevonden.")


@router.post("", response_model=ProjectOut)
def create_user_project(
    payload: ProjectCreate,
    current_user: AuthContext = Depends(get_current_user),
) -> ProjectOut:
    scope_user_id = current_user.acting_user_id or current_user.user_id
    with get_conn() as conn:
        if payload.document_id:
            document = (
                get_document_by_id(conn, payload.document_id)
                if current_user.is_admin
                else get_document(conn, current_user.user_id, payload.document_id)
            )
            if not document:
                raise HTTPException(status_code=404, detail="Document niet gevonden.")
            scope_user_id = document["user_id"]
        try:
            project = create_project(conn, user_id=scope_user_id, name=payload.name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        log_user_activity_safely(
            user_id=scope_user_id,
            event_type="project_created",
            metadata={
                "project_id": project.get("id"),
                "name": project.get("name"),
                **activity_actor_metadata(current_user, scope_user_id),
            },
        )
        return ProjectOut(**project, can_delete=True)


@router.post("/loose", response_model=ProjectOut)
def create_user_loose_project(current_user: AuthContext = Depends(get_current_user)) -> ProjectOut:
    """A project for an upload done "without a project" (see create_loose_project).

    Each such upload gets its own, so reports uploaded together pair and
    unrelated uploads never do.
    """
    scope_user_id = current_user.acting_user_id or current_user.user_id
    label = f"Losse upload {datetime.now(ZoneInfo('Europe/Amsterdam')):%d-%m-%Y %H:%M}"
    with get_conn() as conn:
        project = create_loose_project(conn, user_id=scope_user_id, label=label)
        log_user_activity_safely(
            user_id=scope_user_id,
            event_type="project_created",
            metadata={
                "project_id": project.get("id"),
                "name": project.get("name"),
                "loose": True,
                **activity_actor_metadata(current_user, scope_user_id),
            },
        )
        return ProjectOut(**project)


@router.delete("/{project_id}", status_code=204)
def delete_user_project(
    project_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> None:
    scope_user_id = current_user.acting_user_id or current_user.user_id
    is_admin = current_user.is_admin and not current_user.acting_user_id
    with get_conn() as conn:
        project = get_project_for_user(conn, user_id=scope_user_id, project_id=project_id, is_admin=is_admin)
        if not project:
            raise HTTPException(status_code=404, detail="Project niet gevonden.")
        # An admin acting as a user keeps the admin's right, as in the organisation routes.
        if not current_user.is_admin and not may_delete_project(project, get_app_user(conn, scope_user_id)):
            raise HTTPException(status_code=403, detail=PROJECT_DELETE_NOT_ALLOWED)
        deleted = delete_project_for_user(
            conn,
            user_id=scope_user_id,
            project_id=project_id,
            is_admin=is_admin,
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="Project niet gevonden.")
