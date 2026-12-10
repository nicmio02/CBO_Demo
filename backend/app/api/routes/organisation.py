"""The signed-in user's own organisation: members, invite links and settings.

Any member may invite people: an invite link is single-use and expires, and who
a member invites is their own responsibility. Only the owner may rename the
organisation, change its logo or remove members, so a hostile invitee cannot
lock everyone else out.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from backend.app.api.deps import AuthContext, forget_cached_account, get_current_user
from backend.app.core.config import get_settings
from backend.app.database import (
    create_company_invite,
    get_app_user,
    get_company,
    get_conn,
    list_company_members,
    list_open_company_invites,
    log_user_activity_safely,
    move_user_to_personal_workspace,
    revoke_company_invite,
    update_company_identity,
)
from backend.app.models import (
    InviteCreatedOut,
    OrganisationInviteOut,
    OrganisationOut,
    OrganisationUpdate,
)
from backend.app.security import new_link_token
from backend.app.services.files import save_logo_upload


router = APIRouter(prefix="/api/organisation", tags=["organisation"])

INVITE_DAYS = 7
# Open invites per organisation; enough for onboarding a team, not for spamming links.
MAX_OPEN_INVITES = 25


def _me(conn, current_user: AuthContext) -> dict:
    # An admin acting as a user manages that user's organisation, for support.
    account = get_app_user(conn, current_user.acting_user_id or current_user.user_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account niet gevonden.")
    return account


def _is_owner(account: dict, current_user: AuthContext) -> bool:
    return account.get("org_role") == "owner" or current_user.is_admin


def _require_owner(account: dict, current_user: AuthContext) -> None:
    if not _is_owner(account, current_user):
        raise HTTPException(status_code=403, detail="Alleen de eigenaar van de organisatie kan dit doen.")


def _require_organisation(company: dict) -> None:
    if company.get("kind") != "organisation":
        raise HTTPException(
            status_code=400,
            detail="Maak van je persoonlijke werkruimte eerst een organisatie om mensen uit te nodigen.",
        )


def _organisation_out(conn, account: dict, current_user: AuthContext) -> OrganisationOut:
    company = get_company(conn, account["company_id"]) or {}
    is_organisation = company.get("kind") == "organisation"
    return OrganisationOut(
        id=company["id"],
        name=company["name"],
        kind=company.get("kind") or "organisation",
        logo_url=company.get("logo_url"),
        my_role="owner" if _is_owner(account, current_user) else "member",
        members=list_company_members(conn, company["id"]),
        invites=list_open_company_invites(conn, company["id"]) if is_organisation else [],
    )


@router.get("", response_model=OrganisationOut)
def get_organisation(current_user: AuthContext = Depends(get_current_user)) -> OrganisationOut:
    with get_conn() as conn:
        return _organisation_out(conn, _me(conn, current_user), current_user)


@router.patch("", response_model=OrganisationOut)
def update_organisation(
    request: OrganisationUpdate,
    current_user: AuthContext = Depends(get_current_user),
) -> OrganisationOut:
    with get_conn() as conn:
        account = _me(conn, current_user)
        _require_owner(account, current_user)
        name = (request.name or "").strip() or None
        if request.make_organisation and not name:
            raise HTTPException(status_code=400, detail="Bedrijfsnaam is verplicht.")
        update_company_identity(
            conn,
            company_id=account["company_id"],
            name=name,
            kind="organisation" if request.make_organisation else None,
        )
        return _organisation_out(conn, account, current_user)


@router.post("/logo", response_model=OrganisationOut)
async def upload_organisation_logo(
    file: UploadFile = File(...),
    current_user: AuthContext = Depends(get_current_user),
) -> OrganisationOut:
    with get_conn() as conn:
        account = _me(conn, current_user)
        _require_owner(account, current_user)
    try:
        logo_url = await save_logo_upload(get_settings().upload_dir, file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with get_conn() as conn:
        update_company_identity(conn, company_id=account["company_id"], logo_url=logo_url)
        return _organisation_out(conn, account, current_user)


@router.post("/invites", response_model=InviteCreatedOut, status_code=201)
def create_invite(current_user: AuthContext = Depends(get_current_user)) -> InviteCreatedOut:
    with get_conn() as conn:
        account = _me(conn, current_user)
        company = get_company(conn, account["company_id"]) or {}
        _require_organisation(company)
        if len(list_open_company_invites(conn, company["id"])) >= MAX_OPEN_INVITES:
            raise HTTPException(
                status_code=400,
                detail="Er staan te veel open uitnodigingen. Trek er eerst een paar in.",
            )
        token, token_hash = new_link_token()
        invite = create_company_invite(
            conn,
            invite_id=uuid.uuid4().hex,
            company_id=company["id"],
            token_hash=token_hash,
            created_by=account["id"],
            expires_at=datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS),
        )
    log_user_activity_safely(
        user_id=account["id"],
        event_type="invite_created",
        metadata={"company_id": company["id"], "invite_id": invite["id"]},
    )
    return InviteCreatedOut(
        invite=OrganisationInviteOut(
            **invite,
            created_by_name=account.get("display_name") or account.get("username") or account["email"],
        ),
        url=f"{get_settings().public_url}/invite/{token}",
    )


@router.delete("/invites/{invite_id}", status_code=204)
def cancel_invite(invite_id: str, current_user: AuthContext = Depends(get_current_user)) -> Response:
    with get_conn() as conn:
        account = _me(conn, current_user)
        if not revoke_company_invite(conn, company_id=account["company_id"], invite_id=invite_id):
            raise HTTPException(status_code=404, detail="Uitnodiging niet gevonden.")
    return Response(status_code=204)


@router.delete("/members/{member_id}", status_code=204)
def remove_member(member_id: str, current_user: AuthContext = Depends(get_current_user)) -> Response:
    with get_conn() as conn:
        account = _me(conn, current_user)
        _require_owner(account, current_user)
        if member_id == account["id"]:
            raise HTTPException(status_code=400, detail="Je kunt jezelf niet uit de organisatie verwijderen.")
        member = get_app_user(conn, member_id)
        if not member or member["company_id"] != account["company_id"] or member.get("is_admin"):
            raise HTTPException(status_code=404, detail="Lid niet gevonden.")
        move_user_to_personal_workspace(conn, account_id=member_id, company_id=account["company_id"])
    forget_cached_account(member_id)
    log_user_activity_safely(
        user_id=member_id,
        event_type="removed_from_organisation",
        metadata={"company_id": account["company_id"], "removed_by": account["id"]},
    )
    return Response(status_code=204)
