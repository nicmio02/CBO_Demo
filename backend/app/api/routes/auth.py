from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
import secrets
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from psycopg.errors import UniqueViolation

from backend.app.api.deps import forget_cached_account, get_user_id
from backend.app.core.agreements import AGREEMENT_VERSIONS, REQUIRED_AGREEMENTS
from backend.app.core.config import get_settings
from backend.app.database import (
    claim_company_invite,
    create_company_account,
    create_company_user,
    create_email_token,
    get_app_setting,
    get_app_user_by_login,
    get_conn,
    get_latest_user_agreements,
    get_open_invite,
    list_admin_emails,
    log_user_activity,
    log_user_activity_safely,
    mark_email_verified,
    record_user_agreements,
    set_invite_accepted_by,
    update_app_user_password,
    use_email_token,
)
from backend.app.models import (
    EmailRequest,
    InviteInfoOut,
    LocalLoginOut,
    LocalLoginRequest,
    PasswordResetRequest,
    RegisterAccountOut,
    RegisterRequest,
    TokenRequest,
)
from backend.app.security import (
    create_access_token,
    hash_link_token,
    hash_password,
    new_link_token,
    verify_password,
)
from backend.app.services.mail import (
    send_already_registered_mail,
    send_password_reset_mail,
    send_signup_notice_mail,
    send_verification_mail,
)


router = APIRouter(prefix="/api/auth", tags=["auth"])

# app_settings key behind the admin's "require email verification" switch.
EMAIL_VERIFICATION_SETTING = "email_verification_required"
VERIFY_TOKEN_HOURS = 24
RESET_TOKEN_HOURS = 1

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

ACCOUNT_EXISTS = "Deze gebruikersnaam of e-mail bestaat al."
INVALID_INVITE = "Deze uitnodiging is ongeldig of verlopen."
INVALID_LINK = "Deze link is ongeldig of verlopen."
EMAIL_NOT_VERIFIED = "Bevestig eerst je e-mailadres via de link in je inbox."
PENDING_APPROVAL = "Je account wacht nog op goedkeuring door een beheerder. Je krijgt een e-mail zodra het is goedgekeurd."
AGREEMENT_REQUIRED = "Ga akkoord met de gegevensverklaring om verder te gaan."


def email_verification_switched_on(conn) -> bool:
    return bool(get_app_setting(conn, EMAIL_VERIFICATION_SETTING, False))


def session_for(user: dict) -> LocalLoginOut | None:
    settings = get_settings()
    if not settings.local_jwt_secret:
        return None
    return LocalLoginOut(
        access_token=create_access_token(user, settings),
        user={
            "id": user["id"],
            "email": user["email"],
            "username": user.get("username") or user["email"],
            "user_metadata": {"full_name": user.get("display_name")},
            "app_metadata": {
                "role": "admin" if user["is_admin"] else "user",
                "is_admin": user["is_admin"],
                "company_id": user["company_id"],
                "company_name": user.get("company_name"),
                "org_role": user.get("org_role"),
            },
        },
    )


def _expires_in(hours: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=hours)


def _missing_agreements(conn, user_id: str) -> list[str]:
    latest = get_latest_user_agreements(conn, user_id)
    return [
        agreement
        for agreement in REQUIRED_AGREEMENTS
        if not (
            latest.get(agreement)
            and latest[agreement]["accepted"]
            and latest[agreement]["version"] == AGREEMENT_VERSIONS[agreement]
        )
    ]


_dummy_hash: str | None = None


def _check_password(user: dict | None, password: str) -> bool:
    # An unknown login still costs one hash, so response time doesn't reveal
    # which addresses have an account.
    global _dummy_hash
    if user is None:
        _dummy_hash = _dummy_hash or hash_password(secrets.token_hex(16))
        verify_password(password, _dummy_hash)
        return False
    return verify_password(password, user["password_hash"])


@router.get("/invites/{token}", response_model=InviteInfoOut)
def get_invite(token: str) -> InviteInfoOut:
    with get_conn() as conn:
        invite = get_open_invite(conn, hash_link_token(token))
    if not invite:
        raise HTTPException(status_code=404, detail=INVALID_INVITE)
    return InviteInfoOut(**invite)


@router.post("/register", response_model=RegisterAccountOut, status_code=201)
def register_account(request: RegisterRequest, background: BackgroundTasks) -> RegisterAccountOut:
    display_name = request.display_name.strip()
    email = request.email.strip().lower()
    if not display_name:
        raise HTTPException(status_code=400, detail="Naam is verplicht.")
    if not EMAIL_PATTERN.match(email):
        raise HTTPException(status_code=400, detail="Vul een geldig e-mailadres in.")
    # Every account belongs to an organisation (decided 2026-12-04).
    if request.mode not in ("organisation", "invite"):
        raise HTTPException(status_code=400, detail="Ongeldige registratiemodus.")
    if not request.accept_data_agreement:
        raise HTTPException(status_code=400, detail=AGREEMENT_REQUIRED)

    settings = get_settings()
    token_hash = hash_link_token(request.invite_token or "")
    with get_conn(settings) as conn:
        verify = email_verification_switched_on(conn)

        if request.mode == "organisation":
            company_name = (request.organisation_name or "").strip()
            if not company_name:
                raise HTTPException(status_code=400, detail="Bedrijfsnaam is verplicht.")
        elif request.mode == "invite":
            invite = get_open_invite(conn, token_hash) if request.invite_token else None
            if not invite:
                raise HTTPException(status_code=400, detail=INVALID_INVITE)
            company_name = invite["company_name"]

        # Addresses on the admin list are granted admin by the backend, so no one
        # may register them; answer as for any taken address.
        reserved = email in {entry.lower() for entry in settings.admin_user_ids}
        existing = get_app_user_by_login(conn, email)
        account_id = uuid.uuid4().hex
        if not reserved and not existing:
            try:
                if request.mode == "invite":
                    claimed = claim_company_invite(conn, token_hash=token_hash)
                    if not claimed:
                        conn.rollback()
                        raise HTTPException(status_code=400, detail=INVALID_INVITE)
                    create_company_user(
                        conn,
                        account_id=account_id,
                        company_id=claimed["company_id"],
                        username=email,
                        email=email,
                        password_hash=hash_password(request.password),
                        display_name=display_name,
                        status="pending",
                        email_verification_required=verify,
                        commit=False,
                    )
                    set_invite_accepted_by(conn, invite_id=claimed["id"], user_id=account_id)
                else:
                    create_company_account(
                        conn,
                        company_id=uuid.uuid4().hex,
                        account_id=account_id,
                        company_name=company_name,
                        contact_name=None,
                        contact_email=None,
                        contact_phone=None,
                        address=None,
                        notes=None,
                        logo_url=None,
                        primary_color="#236b38",
                        secondary_color="#174d2a",
                        accent_color="#ffb13d",
                        account_username=email,
                        account_email=email,
                        password_hash=hash_password(request.password),
                        kind="organisation",
                        display_name=display_name,
                        status="pending",
                        email_verification_required=verify,
                        commit=False,
                    )
                record_user_agreements(
                    conn,
                    user_id=account_id,
                    decisions={
                        "data": (AGREEMENT_VERSIONS["data"], True),
                        "contact": (AGREEMENT_VERSIONS["contact"], request.accept_contact),
                    },
                    commit=False,
                )
                conn.commit()
            except UniqueViolation:
                # Someone registered the same address between the check and the insert.
                conn.rollback()
                existing = get_app_user_by_login(conn, email) or {"email": email}

        if reserved or existing:
            if not verify:
                raise HTTPException(status_code=409, detail=ACCOUNT_EXISTS)
            # With verification on, answer exactly as for a new account and tell
            # the address's owner instead, so sign-up can't be used to probe.
            if existing:
                background.add_task(send_already_registered_mail, existing["email"])
            return RegisterAccountOut(status="verify_email", email=email, company_name=company_name)

        log_user_activity(conn, user_id=account_id, event_type="signup", metadata={"mode": request.mode})
        for admin_email in list_admin_emails(conn, settings.admin_user_ids):
            background.add_task(
                send_signup_notice_mail,
                admin_email,
                name=display_name,
                email=email,
                organisation=company_name,
                joining=request.mode == "invite",
            )
        if verify:
            token, new_hash = new_link_token()
            create_email_token(
                conn,
                user_id=account_id,
                purpose="verify",
                token_hash=new_hash,
                expires_at=_expires_in(VERIFY_TOKEN_HOURS),
            )
            background.add_task(send_verification_mail, email, token)
            return RegisterAccountOut(status="verify_email", email=email, company_name=company_name)

    return RegisterAccountOut(status="pending_approval", email=email, company_name=company_name)


@router.post("/local/login", response_model=LocalLoginOut)
def local_login(request: LocalLoginRequest) -> LocalLoginOut:
    settings = get_settings()
    if not settings.local_jwt_secret:
        raise HTTPException(status_code=500, detail="Lokale login is niet geconfigureerd.")

    with get_conn(settings) as conn:
        login = (request.username or request.email or "").strip()
        user = get_app_user_by_login(conn, login) if login else None
        if not _check_password(user, request.password):
            raise HTTPException(status_code=401, detail="Ongeldige e-mail of wachtwoord.")

        status = user.get("status")
        if status == "paused":
            raise HTTPException(status_code=403, detail="Je account is gepauzeerd. Neem contact op met de beheerder.")
        if status in ("removed", "rejected"):
            raise HTTPException(status_code=403, detail="Dit account is verwijderd. Neem contact op met de beheerder.")
        # Before the approval check: confirming the address is the step the
        # person can take themselves while they wait.
        if user.get("email_verification_required") and not user.get("email_verified_at"):
            raise HTTPException(status_code=403, detail=EMAIL_NOT_VERIFIED)
        if status == "pending":
            raise HTTPException(status_code=403, detail=PENDING_APPROVAL)

        if _missing_agreements(conn, user["id"]):
            if not request.accept_data_agreement:
                raise HTTPException(status_code=403, detail=AGREEMENT_REQUIRED)
            decisions = {"data": (AGREEMENT_VERSIONS["data"], True)}
            if request.accept_contact is not None:
                decisions["contact"] = (AGREEMENT_VERSIONS["contact"], request.accept_contact)
            record_user_agreements(conn, user_id=user["id"], decisions=decisions)

    return session_for(user)


@router.post("/verify-email")
def verify_email(request: TokenRequest) -> dict[str, bool]:
    with get_conn() as conn:
        user_id = use_email_token(conn, token_hash=hash_link_token(request.token), purpose="verify")
        if not user_id:
            raise HTTPException(status_code=400, detail=INVALID_LINK)
        mark_email_verified(conn, user_id)
    forget_cached_account(user_id)
    return {"ok": True}


@router.post("/resend-verification")
def resend_verification(request: EmailRequest, background: BackgroundTasks) -> dict[str, bool]:
    # Same answer whatever the address, so it can't be used to probe for accounts.
    email = request.email.strip().lower()
    with get_conn() as conn:
        user = get_app_user_by_login(conn, email) if email else None
        if (
            user
            and user.get("status") in ("approved", "pending")
            and user.get("email_verification_required")
            and not user.get("email_verified_at")
        ):
            token, token_hash = new_link_token()
            create_email_token(
                conn,
                user_id=user["id"],
                purpose="verify",
                token_hash=token_hash,
                expires_at=_expires_in(VERIFY_TOKEN_HOURS),
            )
            background.add_task(send_verification_mail, user["email"], token)
    return {"ok": True}


@router.post("/forgot-password")
def forgot_password(request: EmailRequest, background: BackgroundTasks) -> dict[str, bool]:
    # Same answer whatever the address, so it can't be used to probe for accounts.
    email = request.email.strip().lower()
    with get_conn() as conn:
        user = get_app_user_by_login(conn, email) if email else None
        if user and user.get("status") == "approved":
            token, token_hash = new_link_token()
            create_email_token(
                conn,
                user_id=user["id"],
                purpose="reset",
                token_hash=token_hash,
                expires_at=_expires_in(RESET_TOKEN_HOURS),
            )
            background.add_task(send_password_reset_mail, user["email"], token)
    return {"ok": True}


@router.post("/reset-password")
def reset_password(request: PasswordResetRequest) -> dict[str, bool]:
    with get_conn() as conn:
        user_id = use_email_token(conn, token_hash=hash_link_token(request.token), purpose="reset")
        if not user_id:
            raise HTTPException(status_code=400, detail=INVALID_LINK)
        update_app_user_password(conn, account_id=user_id, password_hash=hash_password(request.password))
        # The link reached the inbox, which is all verification proves.
        mark_email_verified(conn, user_id)
    forget_cached_account(user_id)
    log_user_activity_safely(user_id=user_id, event_type="password_reset")
    return {"ok": True}


@router.post("/session-ping")
def session_ping(user_id: str = Depends(get_user_id)) -> dict[str, bool]:
    with get_conn() as conn:
        log_user_activity(conn, user_id=user_id, event_type="login")
    return {"ok": True}
