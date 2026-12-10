"""
merge.py
--------
API routes for the WBO ↔ supplement merge layer.

Endpoints:
  GET  /api/merge/projects/{project_id}
    – What pairs in the project, the conflicts, and the samples left over.
  POST /api/merge/projects/{project_id}/pair
    – Pair the project's reports again and return the counts.
  POST /api/merge/projects/{project_id}/choices
    – Pair two samples by hand, keep them apart, or leave it to the matching.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.app.api.deps import AuthContext, get_current_user
from backend.app.api.deps import activity_actor_metadata
from backend.app.database import get_conn, get_project_for_user
from backend.app.database import log_user_activity_safely
from backend.app.models import PairChoiceIn, PairingOverviewOut
from backend.app.services.merger_service import choose_pairing, pair_project, project_pairing_overview

router = APIRouter(prefix="/api/merge", tags=["merge"])


def _project_owner(conn, project_id: str, current_user: AuthContext) -> tuple[str, dict]:
    user_id = current_user.acting_user_id or current_user.user_id
    project = get_project_for_user(
        conn, user_id=user_id, project_id=project_id,
        is_admin=current_user.is_admin,
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project niet gevonden.")
    return user_id, project


@router.get("/projects/{project_id}", response_model=PairingOverviewOut)
def get_project_pairing(
    project_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> PairingOverviewOut:
    with get_conn() as conn:
        user_id, _project = _project_owner(conn, project_id, current_user)
        return PairingOverviewOut(**project_pairing_overview(conn, user_id=user_id, project_id=project_id))


@router.post("/projects/{project_id}/pair")
def pair_project_reports(
    project_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> dict:
    """
    Pair the project's WBO samples with their supplement samples and store the
    result (see merger_service.pair_project).

    Returns counts of paired / standalone / orphan / failed-recovery samples,
    conflicts awaiting the user, and pairings whose scoring failed.
    """
    with get_conn() as conn:
        user_id, project = _project_owner(conn, project_id, current_user)
        log_user_activity_safely(
            user_id=user_id,
            event_type="merge",
            metadata={
                "project_id": project_id,
                "project_name": project.get("name"),
                **activity_actor_metadata(current_user, user_id),
            },
        )
        return pair_project(conn, user_id=user_id, project_id=project_id)


@router.post("/projects/{project_id}/choices", response_model=PairingOverviewOut)
def set_project_pair_choice(
    project_id: str,
    payload: PairChoiceIn,
    current_user: AuthContext = Depends(get_current_user),
) -> PairingOverviewOut:
    with get_conn() as conn:
        user_id, project = _project_owner(conn, project_id, current_user)
        try:
            overview = choose_pairing(
                conn, user_id=user_id, project_id=project_id,
                wbo=payload.wbo.model_dump(), supplement=payload.supplement.model_dump(),
                choice=payload.choice,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        log_user_activity_safely(
            user_id=user_id,
            event_type="merge",
            metadata={
                "project_id": project_id,
                "project_name": project.get("name"),
                "choice": payload.choice,
                **activity_actor_metadata(current_user, user_id),
            },
        )
        return PairingOverviewOut(**overview)
