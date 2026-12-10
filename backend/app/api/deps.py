from dataclasses import dataclass
from datetime import datetime
import threading
import time

from fastapi import Header, HTTPException
import jwt

from backend.app.core.config import Settings, get_settings
from backend.app.database import get_app_user, get_conn
from backend.app.security import LOCAL_TOKEN_ISSUER


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    is_admin: bool = False
    acting_user_id: str | None = None


def _decode_app_token(token: str, settings: Settings) -> dict:
    """Verify a bearer token. Only the app's own login tokens are accepted
    (HS256, signed with CBC_LOCAL_JWT_SECRET, issuer LOCAL_TOKEN_ISSUER).

    Supabase tokens were accepted too until 2026-11-17. The live site never used
    them, and that path skipped the per-request account check below, so it is
    gone; bringing Supabase back means adding its verification here again.
    """
    if not settings.local_jwt_secret:
        raise jwt.InvalidTokenError("Login is not configured (CBC_LOCAL_JWT_SECRET).")
    return jwt.decode(
        token,
        settings.local_jwt_secret,
        algorithms=["HS256"],
        audience="authenticated",
        issuer=LOCAL_TOKEN_ISSUER,
        options={"require": ["exp", "iat", "sub", "iss", "aud"]},
    )


# Local tokens live 12 hours, so the account behind one is re-read from app_users
# rather than trusted from the token: a rejected, removed or demoted account loses
# access within ACCOUNT_CACHE_SECONDS instead of at expiry.
ACCOUNT_CACHE_SECONDS = 30.0
_account_cache: dict[str, tuple[float, dict | None]] = {}
_account_cache_lock = threading.Lock()


def _load_local_account(user_id: str) -> dict | None:
    now = time.monotonic()
    with _account_cache_lock:
        cached = _account_cache.get(user_id)
        if cached and now - cached[0] < ACCOUNT_CACHE_SECONDS:
            return cached[1]
    with get_conn() as conn:
        account = get_app_user(conn, user_id)
    with _account_cache_lock:
        _account_cache[user_id] = (now, account)
    return account


def forget_cached_account(user_id: str | None = None) -> None:
    """Drop cached account state, so an admin change takes effect immediately."""
    with _account_cache_lock:
        if user_id is None:
            _account_cache.clear()
        else:
            _account_cache.pop(user_id, None)


def _local_account_usable(account: dict | None, payload: dict) -> bool:
    """Whether the account behind a local token may still use the API.

    Paused and removed accounts, accounts that still have to verify their email,
    and tokens issued before the last password change are all refused.
    """
    if not account or account.get("status") != "approved":
        return False
    if account.get("email_verification_required") and not account.get("email_verified_at"):
        return False
    changed_at = account.get("password_changed_at")
    if changed_at is not None:
        if isinstance(changed_at, str):
            changed_at = datetime.fromisoformat(changed_at)
        # iat is in whole seconds, so a login in the same second as the change counts as after it.
        if int(payload.get("iat") or 0) < int(changed_at.timestamp()):
            return False
    return True


def _is_admin_user(user_id: str, settings: Settings, email: str | None) -> bool:
    """Admin by CBC_ADMIN_USER_IDS (user ids or emails); the database row's
    is_admin is checked by the caller."""
    return user_id in settings.admin_user_ids or (email or "").strip().lower() in settings.admin_user_ids


def get_current_user(
    authorization: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    x_act_as_user_id: str | None = Header(default=None),
) -> AuthContext:
    settings = get_settings()

    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        try:
            payload = _decode_app_token(token, settings)
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=401, detail="Ongeldige sessie. Log opnieuw in.") from exc

        user_id = str(payload.get("sub") or "").strip()
        if not user_id:
            raise HTTPException(status_code=401, detail="Ongeldige sessie. Log opnieuw in.")
        account = _load_local_account(user_id)
        if not _local_account_usable(account, payload):
            raise HTTPException(status_code=401, detail="Dit account heeft geen toegang meer.")
        # Admin rights come from the database row, not the token's claims.
        is_admin = bool(account.get("is_admin")) or _is_admin_user(user_id, settings, account.get("email"))
        acting_user_id = (x_act_as_user_id or "").strip() if is_admin else ""
        return AuthContext(
            user_id=user_id,
            is_admin=is_admin,
            acting_user_id=acting_user_id or None,
        )

    if settings.allow_local_auth:
        user_id = (x_user_id or "localadmin").strip()
        user_id = user_id or "localadmin"
        is_admin = user_id == "localadmin" or _is_admin_user(user_id, settings, None)
        acting_user_id = (x_act_as_user_id or "").strip() if is_admin else ""
        return AuthContext(
            user_id=user_id,
            is_admin=is_admin,
            acting_user_id=acting_user_id or None,
        )

    raise HTTPException(status_code=401, detail="Log in om deze actie uit te voeren.")


def get_user_id(
    authorization: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    x_act_as_user_id: str | None = Header(default=None),
) -> str:
    current_user = get_current_user(
        authorization=authorization,
        x_user_id=x_user_id,
        x_act_as_user_id=x_act_as_user_id,
    )
    return current_user.acting_user_id or current_user.user_id


def activity_actor_metadata(current_user: AuthContext, owner_id: str) -> dict:
    """Mark an activity event an admin performed on someone else's data.

    The event is still logged under the data's owner, but the engagement view
    leaves out events carrying `acting_admin_id`, so admin support work does
    not look like customer usage.
    """
    if current_user.is_admin and current_user.user_id != owner_id:
        return {"acting_admin_id": current_user.user_id}
    return {}
