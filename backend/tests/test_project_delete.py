"""Checks who may delete a project: its creator, the organisation's owner or an admin.

    CBC_TEST_DATABASE_URL=postgresql://... .venv/bin/python -m backend.tests.test_project_delete

Needs an empty, throwaway Postgres database: the schema is created in it and
the account and project tables are emptied first. It refuses to run against
the database in CBC_DATABASE_URL.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

TEST_URL = os.environ.get("CBC_TEST_DATABASE_URL", "")
if not TEST_URL:
    print("Set CBC_TEST_DATABASE_URL to an empty throwaway database.")
    sys.exit(2)
if TEST_URL == os.environ.get("CBC_DATABASE_URL"):
    print("CBC_TEST_DATABASE_URL must not be the app's own database.")
    sys.exit(2)
_UPLOADS = tempfile.TemporaryDirectory(prefix="cbc-project-test-")
os.environ["CBC_DATABASE_URL"] = TEST_URL
# Set before backend/.env is loaded, which never overrides what is already set.
os.environ["CBC_ENV"] = "test"
os.environ["CBC_ALLOW_LOCAL_AUTH"] = "0"
os.environ["CBC_LOCAL_JWT_SECRET"] = "project-test-secret-0123456789abcdef"
os.environ["CBC_UPLOAD_DIR"] = _UPLOADS.name
os.environ["GEMINI_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.api import deps  # noqa: E402
from backend.app.database import create_company_user, get_conn  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.security import hash_password  # noqa: E402

client = TestClient(app)

# (account id, company, org role, is admin)
ACCOUNTS = (
    ("creator", "co-1", "member", False),
    ("colleague", "co-1", "member", False),
    ("owner", "co-1", "owner", False),
    ("other-owner", "co-2", "owner", False),
    ("admin", "co-1", "member", True),
)


def _check(label: str, ok: bool) -> int:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return int(not ok)


def _reset_database() -> None:
    with get_conn() as conn:
        for table in ("user_agreements", "user_activity_log", "projects", "app_users", "companies"):
            conn.execute(f"DELETE FROM {table}")
        for company_id in ("co-1", "co-2"):
            conn.execute(
                "INSERT INTO companies (id, name, created_at, updated_at) VALUES (%s, %s, now(), now())",
                (company_id, company_id),
            )
        conn.commit()
        for account_id, company_id, org_role, is_admin in ACCOUNTS:
            create_company_user(
                conn,
                account_id=account_id,
                company_id=company_id,
                username=account_id,
                email=f"{account_id}@example.com",
                password_hash=hash_password("password-123"),
                is_admin=is_admin,
                org_role=org_role,
            )
    deps.forget_cached_account()


def _headers(account_id: str) -> dict:
    response = client.post(
        "/api/auth/local/login",
        json={"email": f"{account_id}@example.com", "password": "password-123", "accept_data_agreement": True},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create(account_id: str, name: str) -> str:
    response = client.post("/api/projects", headers=_headers(account_id), json={"name": name})
    return response.json()["id"]


def _delete(account_id: str, project_id: str) -> int:
    return client.delete(f"/api/projects/{project_id}", headers=_headers(account_id)).status_code


def _can_delete(account_id: str, project_id: str) -> bool | None:
    projects = client.get("/api/projects", headers=_headers(account_id)).json()
    return next((p["can_delete"] for p in projects if p["id"] == project_id), None)


def _exists(project_id: str) -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM projects WHERE id = %s", (project_id,)).fetchone() is not None


def main() -> int:
    _reset_database()
    failures = 0

    project = _create("creator", "Haven")
    failures += _check("the creator sees it as deletable", _can_delete("creator", project) is True)
    failures += _check("a colleague sees it but not as deletable", _can_delete("colleague", project) is False)
    failures += _check("the organisation's owner sees it as deletable", _can_delete("owner", project) is True)
    failures += _check("a colleague is refused with 403", _delete("colleague", project) == 403)
    failures += _check("a refused delete leaves the project", _exists(project))
    failures += _check("another organisation's owner gets 404", _delete("other-owner", project) == 404)
    failures += _check("the creator may delete it", _delete("creator", project) == 204 and not _exists(project))

    project = _create("creator", "Rivier")
    failures += _check("the organisation's owner may delete it", _delete("owner", project) == 204 and not _exists(project))

    project = _create("creator", "Polder")
    failures += _check("an admin sees it as deletable", _can_delete("admin", project) is True)
    failures += _check("an admin may delete it", _delete("admin", project) == 204 and not _exists(project))

    print("\n" + ("PASS  project delete rights hold" if not failures else f"{failures} FAILURE(S)"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
