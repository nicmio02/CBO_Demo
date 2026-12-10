from __future__ import annotations

from pathlib import Path
import re
import threading
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
import psycopg
from psycopg.errors import UniqueViolation

from backend.app.api.deps import AuthContext, forget_cached_account, get_current_user
from backend.app.api.routes.auth import EMAIL_VERIFICATION_SETTING
from backend.app.api.routes.documents import _document_out
from backend.app.core.config import get_settings
from backend.app.database import (
    ai_calls_last_24h,
    get_ai_check,
    last_ai_check_at,
    list_ai_checks,
    mark_ai_check_reviewed,
    create_company_account,
    create_company_user,
    delete_app_user_permanently,
    delete_company,
    get_app_setting,
    get_app_user,
    log_user_activity_safely,
    release_email_verification,
    set_app_setting,
    set_company_owner,
    get_latest_job_for_document,
    get_conn,
    get_company,
    get_processing_run,
    list_processing_run_events,
    list_processing_runs,
    list_processing_runs_for_document,
    list_account_engagement,
    list_admin_upload_alerts,
    list_all_documents,
    list_app_users,
    list_companies,
    list_organisations,
    list_pending_app_users,
    move_pending_user_to_company,
    list_user_activity,
    mark_admin_upload_alert_read,
    mark_all_admin_upload_alerts_read,
    mark_stale_processing_jobs,
    update_company,
    update_app_user_password,
    update_app_user_status,
)
from backend.app.models import (
    AICheckOut,
    AIHealthOut,
    AccountDeleteConfirm,
    AccountEngagementOut,
    AccountOut,
    AccountPasswordReset,
    AdminSettingsOut,
    AdminSettingsUpdate,
    AdminOverviewOut,
    AdminUploadAlertOut,
    CompanyAccountCreate,
    CompanyOut,
    CompanyUpdate,
    CompanyUserCreate,
    PendingAccountOut,
    PendingApproval,
    ProcessingRunEventOut,
    ProcessingRunDetailOut,
    ProcessingRunOut,
    UserActivityOut,
)
from backend.app.security import hash_password
from backend.app.services.files import logo_dir, save_logo_upload
from backend.app.services import ai_checks
from backend.app.services.mail import mail_configured, send_account_approved_mail
from backend.app.services.org_matching import similar_companies


router = APIRouter(prefix="/api/admin", tags=["admin"])

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def require_admin(current_user: AuthContext = Depends(get_current_user)) -> AuthContext:
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin toegang vereist.")
    return current_user


def _clean_optional(value: str | None) -> str | None:
    cleaned = (value or "").strip()
    return cleaned or None


def _color(value: str, fallback: str) -> str:
    cleaned = (value or "").strip()
    if not HEX_COLOR.match(cleaned):
        return fallback
    return cleaned


def _logo_dir() -> Path:
    return logo_dir(get_settings().upload_dir)


@router.get("/overview", response_model=AdminOverviewOut)
def admin_overview(_: AuthContext = Depends(require_admin)) -> AdminOverviewOut:
    with get_conn() as conn:
        documents = [
            _document_out(doc, get_latest_job_for_document(conn, doc["user_id"], doc["id"]))
            for doc in list_all_documents(conn)
        ]
        companies = [CompanyOut(**company) for company in list_companies(conn)]
        accounts = [AccountOut(**account) for account in list_app_users(conn)]
    return AdminOverviewOut(companies=companies, accounts=accounts, documents=documents)


@router.get("/upload-alerts", response_model=list[AdminUploadAlertOut])
def upload_alerts(
    limit: int = Query(default=60, ge=1, le=200),
    _: AuthContext = Depends(require_admin),
) -> list[AdminUploadAlertOut]:
    with get_conn() as conn:
        mark_stale_processing_jobs(conn)
        return [
            AdminUploadAlertOut(**alert)
            for alert in list_admin_upload_alerts(conn, limit=limit)
        ]


@router.post("/upload-alerts/{document_id}/read")
def mark_upload_alert_read(
    document_id: str,
    _: AuthContext = Depends(require_admin),
) -> dict[str, bool | str]:
    with get_conn() as conn:
        if not mark_admin_upload_alert_read(conn, document_id):
            raise HTTPException(status_code=404, detail="Uploadmelding niet gevonden.")
    return {"document_id": document_id, "is_read": True}


@router.post("/upload-alerts/read-all")
def mark_all_upload_alerts_read(
    _: AuthContext = Depends(require_admin),
) -> dict[str, int]:
    with get_conn() as conn:
        count = mark_all_admin_upload_alerts_read(conn)
    return {"marked_read": count}


@router.get("/activity", response_model=list[UserActivityOut])
def activity_log(
    limit: int = Query(default=100, ge=1, le=300),
    event_type: str | None = Query(default=None),
    _: AuthContext = Depends(require_admin),
) -> list[UserActivityOut]:
    with get_conn() as conn:
        return [
            UserActivityOut(**row)
            for row in list_user_activity(conn, limit=limit, event_type=event_type)
        ]


ENGAGEMENT_WINDOWS = {7, 30, 90}


@router.get("/engagement", response_model=list[AccountEngagementOut])
def account_engagement(
    days: int = Query(default=30),
    _: AuthContext = Depends(require_admin),
) -> list[AccountEngagementOut]:
    if days not in ENGAGEMENT_WINDOWS:
        raise HTTPException(status_code=400, detail="Kies een periode van 7, 30 of 90 dagen.")
    with get_conn() as conn:
        return [AccountEngagementOut(**row) for row in list_account_engagement(conn, days=days)]


@router.get("/activity/accounts/{user_id}", response_model=list[UserActivityOut])
def account_activity_log(
    user_id: str,
    limit: int = Query(default=200, ge=1, le=500),
    _: AuthContext = Depends(require_admin),
) -> list[UserActivityOut]:
    with get_conn() as conn:
        return [
            UserActivityOut(**row)
            for row in list_user_activity(conn, limit=limit, user_id=user_id)
        ]


@router.get("/monitor/runs", response_model=list[ProcessingRunOut])
def monitor_runs(
    limit: int = Query(default=80, ge=1, le=250),
    _: AuthContext = Depends(require_admin),
) -> list[ProcessingRunOut]:
    try:
        with get_conn() as conn:
            mark_stale_processing_jobs(conn)
            return [ProcessingRunOut(**run) for run in list_processing_runs(conn, limit=limit)]
    except psycopg.Error:
        return []


@router.get("/monitor/runs/{run_id}", response_model=ProcessingRunDetailOut)
def monitor_run_detail(
    run_id: str,
    _: AuthContext = Depends(require_admin),
) -> ProcessingRunDetailOut:
    try:
        with get_conn() as conn:
            run = get_processing_run(conn, run_id)
            if not run:
                raise HTTPException(status_code=404, detail="Monitor run niet gevonden.")
            events = [ProcessingRunEventOut(**event) for event in list_processing_run_events(conn, run_id)]
            document_runs = [
                ProcessingRunOut(**item)
                for item in list_processing_runs_for_document(conn, run["document_id"])
            ]
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Monitor data is tijdelijk niet beschikbaar.") from exc
    return ProcessingRunDetailOut(**run, events=events, document_runs=document_runs)


@router.get("/monitor/documents/{document_id}/runs", response_model=list[ProcessingRunOut])
def monitor_document_runs(
    document_id: str,
    limit: int = Query(default=40, ge=1, le=100),
    _: AuthContext = Depends(require_admin),
) -> list[ProcessingRunOut]:
    try:
        with get_conn() as conn:
            return [
                ProcessingRunOut(**run)
                for run in list_processing_runs_for_document(conn, document_id, limit=limit)
            ]
    except psycopg.Error:
        return []


@router.post("/logos")
async def upload_logo(
    file: UploadFile = File(...),
    _: AuthContext = Depends(require_admin),
) -> dict[str, str]:
    try:
        logo_url = await save_logo_upload(get_settings().upload_dir, file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"logo_url": logo_url}


# Logo filenames are "<uuid4 hex><ext>", assigned by save_logo_upload.
LOGO_FILENAME = re.compile(r"^[0-9a-f]{32}\.(png|jpg|webp|svg)$")


@router.get("/logos/{filename}")
def get_logo(filename: str) -> FileResponse:
    """Serve a company logo.

    Deliberately unauthenticated, unlike the rest of this router: the URL is used
    as an <img src> on the sign-in and branding screens, and an image request
    cannot carry the bearer token the rest of the API requires. Exposure is
    limited by only serving unguessable uuid4 filenames from the logo directory,
    so the endpoint cannot be used to enumerate what has been uploaded.
    """
    safe_name = Path(filename).name
    if not LOGO_FILENAME.match(safe_name):
        raise HTTPException(status_code=404, detail="Logo niet gevonden.")
    path = _logo_dir() / safe_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Logo niet gevonden.")
    return FileResponse(
        str(path),
        headers={
            # An uploaded SVG is script-capable; stop it being sniffed into
            # something else and stop it running anything if opened directly.
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
            "Cache-Control": "public, max-age=86400",
        },
    )


@router.post("/company-accounts", response_model=CompanyOut, status_code=201)
def create_company_account_endpoint(
    request: CompanyAccountCreate,
    _: AuthContext = Depends(require_admin),
) -> CompanyOut:
    company_name = request.company_name.strip()
    account_username = (request.account_username or request.account_email or "").strip().lower()
    account_email = (request.account_email or account_username).strip().lower()
    if not company_name:
        raise HTTPException(status_code=400, detail="Bedrijfsnaam is verplicht.")
    if not account_username:
        raise HTTPException(status_code=400, detail="Gebruikersnaam is verplicht.")

    with get_conn() as conn:
        try:
            company = create_company_account(
                conn,
                company_id=uuid.uuid4().hex,
                account_id=uuid.uuid4().hex,
                company_name=company_name,
                contact_name=_clean_optional(request.contact_name),
                contact_email=_clean_optional(request.contact_email),
                contact_phone=_clean_optional(request.contact_phone),
                address=_clean_optional(request.address),
                notes=_clean_optional(request.notes),
                logo_url=_clean_optional(request.logo_url),
                primary_color=_color(request.primary_color, "#236b38"),
                secondary_color=_color(request.secondary_color, "#174d2a"),
                accent_color=_color(request.accent_color, "#ffb13d"),
                account_username=account_username,
                account_email=account_email,
                password_hash=hash_password(request.password),
            )
        except UniqueViolation as exc:
            conn.rollback()
            raise HTTPException(status_code=409, detail="Deze gebruikersnaam bestaat al.") from exc

    return CompanyOut(**company, account_count=1, document_count=0)


@router.patch("/companies/{company_id}", response_model=CompanyOut)
def update_company_endpoint(
    company_id: str,
    request: CompanyUpdate,
    _: AuthContext = Depends(require_admin),
) -> CompanyOut:
    with get_conn() as conn:
        existing = get_company(conn, company_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Bedrijf niet gevonden.")

        company_name = (request.company_name or existing["name"] or "").strip()
        if not company_name:
            raise HTTPException(status_code=400, detail="Bedrijfsnaam is verplicht.")

        company = update_company(
            conn,
            company_id=company_id,
            company_name=company_name,
            contact_name=_clean_optional(request.contact_name) if request.contact_name is not None else existing.get("contact_name"),
            contact_email=_clean_optional(request.contact_email) if request.contact_email is not None else existing.get("contact_email"),
            contact_phone=_clean_optional(request.contact_phone) if request.contact_phone is not None else existing.get("contact_phone"),
            address=_clean_optional(request.address) if request.address is not None else existing.get("address"),
            notes=_clean_optional(request.notes) if request.notes is not None else existing.get("notes"),
            logo_url=_clean_optional(request.logo_url) if request.logo_url is not None else existing.get("logo_url"),
            primary_color=_color(request.primary_color or existing.get("primary_color"), "#236b38"),
            secondary_color=_color(request.secondary_color or existing.get("secondary_color"), "#174d2a"),
            accent_color=_color(request.accent_color or existing.get("accent_color"), "#ffb13d"),
        )
        account_count = int(existing.get("account_count") or 0)
        document_count = int(existing.get("document_count") or 0)

    return CompanyOut(**company, account_count=account_count, document_count=document_count)


@router.delete("/companies/{company_id}", status_code=204)
def delete_company_endpoint(
    company_id: str,
    _: AuthContext = Depends(require_admin),
) -> Response:
    with get_conn() as conn:
        try:
            result = delete_company(conn, company_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not result:
            raise HTTPException(status_code=404, detail="Bedrijf niet gevonden.")
    # The company's accounts are gone; don't let a cached lookup keep them signed in.
    forget_cached_account()

    for stored_path in result.get("stored_paths") or []:
        try:
            pdf_path = Path(stored_path).expanduser()
            if pdf_path.is_file():
                pdf_path.unlink()
        except OSError:
            pass

    logo_url = (result.get("company") or {}).get("logo_url")
    if logo_url and logo_url.startswith("/api/admin/logos/"):
        logo_path = _logo_dir() / Path(logo_url).name
        try:
            if logo_path.is_file():
                logo_path.unlink()
        except OSError:
            pass

    return Response(status_code=204)


@router.patch("/accounts/{account_id}/password", response_model=AccountOut)
def reset_account_password(
    account_id: str,
    request: AccountPasswordReset,
    _: AuthContext = Depends(require_admin),
) -> AccountOut:
    with get_conn() as conn:
        account = update_app_user_password(
            conn,
            account_id=account_id,
            password_hash=hash_password(request.password),
        )
    if not account:
        raise HTTPException(status_code=404, detail="Account niet gevonden.")
    return AccountOut(**account)


@router.post("/companies/{company_id}/users", response_model=AccountOut, status_code=201)
def create_company_user_endpoint(
    company_id: str,
    request: CompanyUserCreate,
    _: AuthContext = Depends(require_admin),
) -> AccountOut:
    username = request.username.strip().lower()
    email = (request.email or username).strip().lower()
    if not username:
        raise HTTPException(status_code=400, detail="Gebruikersnaam is verplicht.")

    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM companies WHERE id = %s", (company_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Bedrijf niet gevonden.")
        try:
            account = create_company_user(
                conn,
                account_id=uuid.uuid4().hex,
                company_id=company_id,
                username=username,
                email=email,
                password_hash=hash_password(request.password),
            )
        except UniqueViolation as exc:
            conn.rollback()
            raise HTTPException(status_code=409, detail="Deze gebruikersnaam bestaat al.") from exc

    return AccountOut(**account)


@router.get("/pending-accounts", response_model=list[PendingAccountOut])
def list_pending_accounts(_: AuthContext = Depends(require_admin)) -> list[PendingAccountOut]:
    with get_conn() as conn:
        rows = list_pending_app_users(conn)
        organisations = list_organisations(conn)
    pending = []
    for row in rows:
        # Created its organisation at sign-up: its only member, not via an invite.
        new_organisation = (
            not row.get("invited_by")
            and row.get("company_kind") == "organisation"
            and row.get("company_member_count") == 1
        )
        similar = (
            similar_companies(row.get("company_name") or "", organisations, exclude_id=row["company_id"])
            if new_organisation
            else []
        )
        pending.append(PendingAccountOut(**row, new_organisation=new_organisation, similar_companies=similar))
    return pending


@router.post("/pending-accounts/{account_id}/approve", response_model=AccountOut)
def approve_pending_account(
    account_id: str,
    background: BackgroundTasks,
    request: PendingApproval | None = None,
    current_user: AuthContext = Depends(require_admin),
) -> AccountOut:
    with get_conn() as conn:
        account = get_app_user(conn, account_id)
        if not account or account.get("status") != "pending":
            raise HTTPException(status_code=404, detail="Geen wachtende aanmelding gevonden.")
        if request and request.company_id and request.company_id != account["company_id"]:
            if not move_pending_user_to_company(conn, account_id=account_id, company_id=request.company_id):
                raise HTTPException(status_code=400, detail="Deze organisatie bestaat niet.")
        account = update_app_user_status(conn, account_id=account_id, status="approved")
    forget_cached_account(account_id)
    log_user_activity_safely(
        user_id=account_id,
        event_type="account_approved",
        metadata={"acting_admin_id": current_user.user_id, "company_id": account["company_id"]},
    )
    background.add_task(send_account_approved_mail, account["email"], account.get("company_name") or "")
    return AccountOut(**account)


@router.post("/pending-accounts/{account_id}/reject", response_model=AccountOut)
def reject_pending_account(
    account_id: str,
    _: AuthContext = Depends(require_admin),
) -> AccountOut:
    # "removed" rather than the old "rejected": blocked, but an admin can still
    # restore it from the account list if the rejection was a mistake.
    with get_conn() as conn:
        account = update_app_user_status(conn, account_id=account_id, status="removed")
    forget_cached_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account niet gevonden.")
    return AccountOut(**account)


# Account controls. "approved" is the active state; deps.get_current_user lets
# nothing else through, so a pause or removal takes effect on the next request.
ACCOUNT_STATUS_ACTIONS = {
    "pause": "paused",
    "remove": "removed",
    "restore": "approved",
}


@router.post("/accounts/{account_id}/{action}", response_model=AccountOut)
def change_account_status(
    account_id: str,
    action: str,
    current_user: AuthContext = Depends(require_admin),
) -> AccountOut:
    status = ACCOUNT_STATUS_ACTIONS.get(action)
    if not status:
        raise HTTPException(status_code=404, detail="Onbekende actie.")
    if account_id == current_user.user_id and status != "approved":
        raise HTTPException(status_code=400, detail="Je kunt je eigen account niet pauzeren of verwijderen.")
    with get_conn() as conn:
        if not get_app_user(conn, account_id):
            raise HTTPException(status_code=404, detail="Account niet gevonden.")
        account = update_app_user_status(conn, account_id=account_id, status=status)
    forget_cached_account(account_id)
    log_user_activity_safely(
        user_id=account_id,
        event_type=f"account_{action}",
        metadata={"acting_admin_id": current_user.user_id},
    )
    return AccountOut(**account)


@router.patch("/accounts/{account_id}/owner", response_model=AccountOut)
def make_account_owner(
    account_id: str,
    current_user: AuthContext = Depends(require_admin),
) -> AccountOut:
    with get_conn() as conn:
        account = set_company_owner(conn, account_id=account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account niet gevonden.")
    log_user_activity_safely(
        user_id=account_id,
        event_type="account_made_owner",
        metadata={"acting_admin_id": current_user.user_id},
    )
    return AccountOut(**account)


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account_permanently(
    account_id: str,
    request: AccountDeleteConfirm,
    _: AuthContext = Depends(require_admin),
) -> Response:
    """Erase an account and its data, for a GDPR erasure request.

    Only a removed account can be erased, and only with its email typed in, so
    one misclick cannot destroy data that a restore would otherwise bring back.
    """
    with get_conn() as conn:
        account = get_app_user(conn, account_id)
        if not account:
            raise HTTPException(status_code=404, detail="Account niet gevonden.")
        if account.get("status") != "removed":
            raise HTTPException(status_code=400, detail="Verwijder het account eerst voordat je het definitief wist.")
        if request.confirm_email.strip().lower() != account["email"].lower():
            raise HTTPException(status_code=400, detail="Het e-mailadres komt niet overeen.")
        try:
            result = delete_app_user_permanently(conn, account_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    forget_cached_account(account_id)

    for stored_path in (result or {}).get("stored_paths") or []:
        try:
            pdf_path = Path(stored_path).expanduser()
            if pdf_path.is_file():
                pdf_path.unlink()
        except OSError:
            pass
    return Response(status_code=204)


def _admin_settings(conn) -> AdminSettingsOut:
    return AdminSettingsOut(
        email_verification_required=bool(get_app_setting(conn, EMAIL_VERIFICATION_SETTING, False)),
        mail_configured=mail_configured(),
    )


@router.get("/settings", response_model=AdminSettingsOut)
def get_admin_settings(_: AuthContext = Depends(require_admin)) -> AdminSettingsOut:
    with get_conn() as conn:
        return _admin_settings(conn)


@router.put("/settings", response_model=AdminSettingsOut)
def update_admin_settings(
    request: AdminSettingsUpdate,
    current_user: AuthContext = Depends(require_admin),
) -> AdminSettingsOut:
    settings = get_settings()
    # Without outgoing mail nobody could ever verify. Development prints the
    # emails to the log instead, so it may switch verification on to test it.
    if request.email_verification_required and not mail_configured() and settings.environment != "development":
        raise HTTPException(
            status_code=400,
            detail="E-mail is nog niet ingesteld (CBC_SMTP_HOST / CBC_MAIL_FROM), dus verificatie kan niet aan.",
        )
    with get_conn() as conn:
        set_app_setting(
            conn,
            EMAIL_VERIFICATION_SETTING,
            request.email_verification_required,
            updated_by=current_user.user_id,
        )
        if not request.email_verification_required:
            # Switching it off also lets in anyone still waiting to verify.
            release_email_verification(conn)
        result = _admin_settings(conn)
    forget_cached_account()
    return result


# ── AI checks: Gemini's advice, never a change to a value ──────────────────

@router.get("/ai/health", response_model=AIHealthOut)
def ai_health(
    refresh: bool = Query(default=False),
    _: AuthContext = Depends(require_admin),
) -> AIHealthOut:
    settings = get_settings()
    health = ai_checks.cached_health(settings, refresh=refresh)
    calls, last_report = 0, None
    try:
        with get_conn() as conn:
            calls = ai_calls_last_24h(conn)
            last_report = last_ai_check_at(conn, "daily_report")
    except psycopg.Error:
        pass
    return AIHealthOut(
        enabled=settings.ai_checks_enabled,
        key_present=health["key_present"],
        reachable=health["reachable"],
        models=health["models"],
        models_missing=health["models_missing"],
        error=health["error"],
        checked_seconds_ago=health["checked_seconds_ago"],
        calls_last_24h=calls,
        daily_call_budget=settings.ai_daily_call_budget,
        spot_check_docs=settings.ai_spotcheck_docs,
        spot_check_hour=settings.ai_spotcheck_hour,
        last_report_at=last_report,
    )


@router.get("/ai/checks", response_model=list[AICheckOut])
def ai_check_list(
    limit: int = Query(default=50, ge=1, le=200),
    kind: str | None = Query(default=None),
    _: AuthContext = Depends(require_admin),
) -> list[AICheckOut]:
    try:
        with get_conn() as conn:
            return [AICheckOut(**row) for row in list_ai_checks(conn, limit=limit, kind=kind)]
    except psycopg.Error:
        return []


@router.get("/ai/checks/{check_id}", response_model=AICheckOut)
def ai_check_detail(
    check_id: str,
    _: AuthContext = Depends(require_admin),
) -> AICheckOut:
    with get_conn() as conn:
        row = get_ai_check(conn, check_id)
    if not row:
        raise HTTPException(status_code=404, detail="AI-controle niet gevonden.")
    return AICheckOut(**row)


@router.post("/ai/checks/{check_id}/reviewed", response_model=AICheckOut)
def ai_check_reviewed(
    check_id: str,
    current_user: AuthContext = Depends(require_admin),
) -> AICheckOut:
    with get_conn() as conn:
        if not mark_ai_check_reviewed(conn, check_id, current_user.user_id):
            raise HTTPException(status_code=404, detail="AI-controle niet gevonden.")
        return AICheckOut(**get_ai_check(conn, check_id))


@router.post("/ai/spot-check", status_code=202)
def ai_spot_check_now(_: AuthContext = Depends(require_admin)) -> dict:
    """Start the daily spot check now, in the background."""
    threading.Thread(target=ai_checks.run_spot_check, args=("manual",), daemon=True).start()
    return {"status": "started"}
