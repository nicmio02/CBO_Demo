from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets

import jwt

from backend.app.core.config import Settings


# Issuer of tokens minted by local_login. The backend uses it to route a token to
# local verification (secret + app_users lookup) rather than Supabase verification.
LOCAL_TOKEN_ISSUER = "cbc-local-auth"


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 390000)
    return f"pbkdf2_sha256$390000${salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iterations, salt, expected = stored_hash.split("$", 3)
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
    return hmac.compare_digest(digest.hex(), expected)


def new_link_token() -> tuple[str, str]:
    """A token for an emailed or shared link, and the hash to store for it.

    Only the hash goes in the database, so a copy of the database holds no
    working invite, verification or reset links.
    """
    token = secrets.token_urlsafe(32)
    return token, hash_link_token(token)


def hash_link_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_access_token(user: dict, settings: Settings) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "aud": "authenticated",
        "iss": LOCAL_TOKEN_ISSUER,
        "sub": user["id"],
        "email": user["email"],
        "username": user.get("username") or user["email"],
        "role": "authenticated",
        "app_metadata": {
            "role": "admin" if user.get("is_admin") else "user",
            "company_id": user.get("company_id"),
            "company_name": user.get("company_name"),
            "is_admin": bool(user.get("is_admin")),
        },
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=12)).timestamp()),
    }
    return jwt.encode(payload, settings.local_jwt_secret, algorithm="HS256")
