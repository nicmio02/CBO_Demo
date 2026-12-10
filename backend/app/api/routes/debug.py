"""Server-side diagnostics: the last unhandled error and the running version.

Open to a logged-in admin, or with the CBC_DEBUG_TOKEN in an X-Debug-Token
header (for when logging in itself is broken). The token used to be a ?token=
query parameter, which ends up in nginx's access log and browser history.
"""

import hmac
import os
import sys

import psycopg
from fastapi import APIRouter, Header, HTTPException

from backend.app.api.deps import get_current_user
from backend.app.core.config import get_settings
from backend.app.core.last_error import clear_last_error, get_last_error


router = APIRouter(prefix="/debug", tags=["debug"])


def _require_debug_access(
    x_debug_token: str | None,
    authorization: str | None,
) -> None:
    settings = get_settings()
    if settings.debug_token and x_debug_token and hmac.compare_digest(
        x_debug_token.encode(), settings.debug_token.encode()
    ):
        return
    if authorization:
        try:
            user = get_current_user(authorization=authorization, x_user_id=None, x_act_as_user_id=None)
        except HTTPException:
            user = None
        if user is not None and user.is_admin:
            return
    raise HTTPException(status_code=403, detail="Forbidden")


@router.get("/last-error")
def last_error(
    x_debug_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> dict:
    _require_debug_access(x_debug_token, authorization)
    payload = get_last_error()
    if payload is None:
        raise HTTPException(status_code=404, detail="No error recorded")
    return payload


@router.post("/clear-error")
def clear_error(
    x_debug_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> dict:
    _require_debug_access(x_debug_token, authorization)
    clear_last_error()
    return {"status": "cleared"}


@router.get("/version")
def version_info(
    x_debug_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> dict:
    _require_debug_access(x_debug_token, authorization)
    return {
        "environment": get_settings().environment,
        "git_commit": (os.environ.get("GIT_SHA") or os.environ.get("CBC_GIT_COMMIT")
                       or os.environ.get("RENDER_GIT_COMMIT", "unknown")),
        "python_version": sys.version,
        "psycopg_version": getattr(psycopg, "__version__", "unknown"),
    }
