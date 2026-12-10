"""Checks for bearer-token verification in backend/app/api/deps.py.

    .venv/bin/python -m backend.tests.test_auth_tokens

No database or network: settings and the app_users lookup are stubbed.
"""
from __future__ import annotations

from dataclasses import replace
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# config.get_settings refuses to load without a connection string.
os.environ.setdefault("CBC_DATABASE_URL", "postgresql://unused/unused")

from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from fastapi import HTTPException  # noqa: E402
import jwt  # noqa: E402

from backend.app.api import deps  # noqa: E402
from backend.app.core.config import get_settings  # noqa: E402
from backend.app.security import create_access_token  # noqa: E402

LOCAL_SECRET = "local-secret-for-tests-0123456789"

SETTINGS = replace(
    get_settings(),
    local_jwt_secret=LOCAL_SECRET,
    allow_local_auth=False,
    admin_user_ids=("admin@demo.example",),
)

ACCOUNTS: dict[str, dict] = {}


def _install_stubs() -> None:
    deps.get_settings = lambda: SETTINGS
    deps._load_local_account = lambda user_id: ACCOUNTS.get(user_id)


def _claims(**overrides) -> dict:
    """A Supabase-style token for user-1 (approved below)."""
    now = int(time.time())
    claims = {
        "aud": "authenticated",
        "iss": "https://project.supabase.co/auth/v1",
        "sub": "u-ok",
        "email": "a@x.nl",
        "role": "authenticated",
        "iat": now,
        "exp": now + 600,
    }
    claims.update(overrides)
    return claims


def _authenticate(token: str) -> deps.AuthContext | int:
    try:
        return deps.get_current_user(
            authorization=f"Bearer {token}", x_user_id=None, x_act_as_user_id=None
        )
    except HTTPException as exc:
        return exc.status_code


def _check(label: str, ok: bool) -> int:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return int(not ok)


def check_foreign_tokens() -> int:
    """Only the app's own login tokens are accepted (Supabase path removed 2026-11-17)."""
    failures = 0
    ACCOUNTS.clear()
    ACCOUNTS["u-ok"] = {"id": "u-ok", "email": "a@x.nl", "status": "approved", "is_admin": False}

    attacker_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode(
        _claims(iss="https://evil.example/auth/v1", app_metadata={"is_admin": True}),
        attacker_key,
        algorithm="RS256",
    )
    failures += _check("attacker-issued RS256 admin token is refused", _authenticate(forged) == 401)
    failures += _check(
        "a Supabase-style RS256 token is refused",
        _authenticate(jwt.encode(_claims(), attacker_key, algorithm="RS256")) == 401,
    )
    failures += _check(
        "a Supabase HS256 token is refused, even signed with the app's own secret",
        _authenticate(jwt.encode(_claims(), LOCAL_SECRET, algorithm="HS256")) == 401,
    )
    failures += _check(
        "a token with the local issuer but another secret is refused",
        _authenticate(jwt.encode(_claims(iss="cbc-local-auth"), "some-other-secret-0123456789", algorithm="HS256"))
        == 401,
    )
    failures += _check(
        "a local-issuer token without an expiry is refused",
        _authenticate(jwt.encode({k: v for k, v in _claims(iss="cbc-local-auth").items() if k != "exp"},
                                 LOCAL_SECRET, algorithm="HS256")) == 401,
    )
    unsigned = jwt.encode(_claims(iss="cbc-local-auth"), None, algorithm="none")
    failures += _check("unsigned token is refused", _authenticate(unsigned) == 401)
    return failures


def check_local_tokens() -> int:
    failures = 0
    ACCOUNTS.clear()
    ACCOUNTS["u-ok"] = {"id": "u-ok", "email": "a@x.nl", "status": "approved", "is_admin": False}
    ACCOUNTS["u-rejected"] = {"id": "u-rejected", "email": "b@x.nl", "status": "rejected", "is_admin": False}
    ACCOUNTS["u-admin"] = {"id": "u-admin", "email": "c@x.nl", "status": "approved", "is_admin": True}

    def local_token(user_id: str, email: str = "a@x.nl", is_admin: bool = False) -> str:
        return create_access_token(
            {"id": user_id, "email": email, "is_admin": is_admin}, SETTINGS
        )

    result = _authenticate(local_token("u-ok"))
    failures += _check(
        "approved local account is accepted",
        isinstance(result, deps.AuthContext) and result.user_id == "u-ok" and not result.is_admin,
    )
    failures += _check(
        "rejected local account is refused despite a valid token",
        _authenticate(local_token("u-rejected")) == 401,
    )
    failures += _check(
        "deleted local account is refused despite a valid token",
        _authenticate(local_token("u-gone")) == 401,
    )
    result = _authenticate(local_token("u-admin"))
    failures += _check(
        "admin comes from the database row",
        isinstance(result, deps.AuthContext) and result.is_admin,
    )

    # A token whose claims say admin (or carry an admin email) is not believed:
    # the row decides. Only the local secret can sign these, but a stale token
    # outliving a demotion looks exactly like this.
    stale = local_token("u-ok", email="admin@demo.example", is_admin=True)
    result = _authenticate(stale)
    failures += _check(
        "admin claims in a local token are ignored",
        isinstance(result, deps.AuthContext) and not result.is_admin,
    )

    now = int(time.time())
    rs_local = jwt.encode(
        {"aud": "authenticated", "iss": "cbc-local-auth", "sub": "u-ok", "iat": now, "exp": now + 600},
        rsa.generate_private_key(public_exponent=65537, key_size=2048),
        algorithm="RS256",
    )
    failures += _check("RS256 token claiming the local issuer is refused", _authenticate(rs_local) == 401)
    return failures


def main() -> int:
    _install_stubs()
    total = 0
    print("Foreign tokens:")
    total += check_foreign_tokens()
    print("\nLocal tokens:")
    total += check_local_tokens()
    print("\n" + ("PASS  token verification holds" if not total else f"{total} FAILURE(S)"))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
