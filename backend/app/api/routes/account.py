from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi import HTTPException, Response

from backend.app.api.deps import AuthContext, get_current_user
from backend.app.api.deps import activity_actor_metadata
from backend.app.core.agreements import AGREEMENT_VERSIONS
from backend.app.database import get_company_theme_for_user, get_conn
from backend.app.database import get_latest_user_agreements, record_user_agreements
from backend.app.database import log_user_activity_safely
from backend.app.models import AgreementsOut, ContactConsentUpdate
from backend.app.models import CompanyThemeOut
from backend.app.models import ClientActivityIn


router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("/theme", response_model=CompanyThemeOut)
def get_account_theme(current_user: AuthContext = Depends(get_current_user)) -> CompanyThemeOut:
    with get_conn() as conn:
        theme = get_company_theme_for_user(conn, current_user.user_id)
    return CompanyThemeOut(**theme) if theme else CompanyThemeOut()


# Events that happen only in the browser (the report is built and printed
# there), so the frontend reports them. Anything else is refused.
CLIENT_ACTIVITY_EVENTS = {"report"}


@router.post("/activity", status_code=204)
def log_client_activity(
    payload: ClientActivityIn,
    current_user: AuthContext = Depends(get_current_user),
) -> Response:
    if payload.event_type not in CLIENT_ACTIVITY_EVENTS:
        raise HTTPException(status_code=400, detail="Onbekend activiteitstype.")
    owner_id = current_user.acting_user_id or current_user.user_id
    metadata = {} if payload.sample_count is None else {"sample_count": payload.sample_count}
    log_user_activity_safely(
        user_id=owner_id,
        event_type=payload.event_type,
        metadata={**metadata, **activity_actor_metadata(current_user, owner_id)},
    )
    return Response(status_code=204)


@router.get("/agreements", response_model=AgreementsOut)
def get_my_agreements(current_user: AuthContext = Depends(get_current_user)) -> AgreementsOut:
    with get_conn() as conn:
        latest = get_latest_user_agreements(conn, current_user.acting_user_id or current_user.user_id)
    data = latest.get("data") or {}
    return AgreementsOut(
        contact=bool((latest.get("contact") or {}).get("accepted")),
        data_version=data.get("version") if data.get("accepted") else None,
        data_accepted_at=data.get("created_at") if data.get("accepted") else None,
    )


@router.put("/agreements/contact", response_model=AgreementsOut)
def set_contact_consent(
    request: ContactConsentUpdate,
    current_user: AuthContext = Depends(get_current_user),
) -> AgreementsOut:
    # Consent is the user's own: an admin acting as someone may not change it.
    if current_user.acting_user_id:
        raise HTTPException(status_code=403, detail="Alleen de gebruiker zelf kan dit wijzigen.")
    with get_conn() as conn:
        record_user_agreements(
            conn,
            user_id=current_user.user_id,
            decisions={"contact": (AGREEMENT_VERSIONS["contact"], request.contact)},
        )
    return get_my_agreements(current_user)
