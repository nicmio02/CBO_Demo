"""Checks for the admin engagement totals in backend/app/database.py.

    CBC_TEST_DATABASE_URL=postgresql://... .venv/bin/python -m backend.tests.test_engagement

Needs an empty, throwaway Postgres database: the schema is created in it and
every table this test touches is emptied first. It refuses to run against the
database in CBC_DATABASE_URL.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import sys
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
os.environ["CBC_DATABASE_URL"] = TEST_URL

from backend.app.api.deps import AuthContext, activity_actor_metadata  # noqa: E402
from backend.app.database import (  # noqa: E402
    get_conn,
    list_account_engagement,
    log_user_activity_safely,
)


def _check(label: str, ok: bool) -> int:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return int(not ok)


def _seed(conn) -> None:
    now = datetime.now(timezone.utc)
    conn.execute("DELETE FROM user_activity_log")
    conn.execute("DELETE FROM app_users")
    conn.execute("DELETE FROM companies")
    conn.execute(
        "INSERT INTO companies (id, name, created_at, updated_at) VALUES ('c1', 'Acme', %s, %s)",
        (now, now),
    )
    for user_id, is_admin, status in (
        ("rising", False, "approved"),
        ("quiet", False, "approved"),
        ("idle", False, "approved"),
        ("pending", False, "pending"),
        ("admin", True, "approved"),
    ):
        conn.execute(
            """
            INSERT INTO app_users
                (id, username, email, password_hash, company_id, is_admin, status, created_at, updated_at)
            VALUES (%s, %s, %s, 'x', 'c1', %s, %s, %s, %s)
            """,
            (user_id, user_id, f"{user_id}@example.com", is_admin, status, now, now),
        )

    def event(user_id, event_type, days_ago, metadata=None):
        conn.execute(
            "INSERT INTO user_activity_log (user_id, event_type, metadata, created_at) VALUES (%s, %s, %s::jsonb, %s)",
            (user_id, event_type, json.dumps(metadata or {}), now - timedelta(days=days_ago)),
        )

    # rising: busy in the last 30 days, a little in the 30 before.
    for days_ago in (1, 1, 2, 5):
        event("rising", "upload", days_ago)
    event("rising", "analysis", 1, {"sample_count": 12})
    event("rising", "analysis", 3, {"sample_count": 3})
    event("rising", "report", 3)
    event("rising", "reprocess", 4)
    event("rising", "upload", 40)
    # An admin acting for "rising": must not count.
    event("rising", "analysis", 1, {"sample_count": 99, "acting_admin_id": "admin"})
    # quiet: only active in the previous window.
    for days_ago in (35, 40, 45):
        event("quiet", "login", days_ago)
    event("quiet", "analysis", 45, {"sample_count": "not-a-number"})
    # admin's own activity: admin accounts are left out entirely.
    event("admin", "upload", 1)
    event("pending", "upload", 1)
    conn.commit()


def main() -> int:
    total = 0
    with get_conn() as conn:
        _seed(conn)
        rows = {row["user_id"]: row for row in list_account_engagement(conn, days=30)}

    total += _check("approved non-admin accounts only, idle ones included",
                    set(rows) == {"rising", "quiet", "idle"})
    rising = rows["rising"]
    total += _check("current uploads", rising["current"]["uploads"] == 4)
    total += _check("previous uploads", rising["previous"]["uploads"] == 1)
    total += _check("active days count distinct days, not events",
                    rising["current"]["active_days"] == 5)
    total += _check("acting-admin events are left out",
                    rising["current"]["analyses"] == 2 and rising["current"]["samples_analysed"] == 15)
    total += _check("reports and reprocesses counted",
                    rising["current"]["reports"] == 1 and rising["current"]["reprocesses"] == 1)
    quiet = rows["quiet"]
    total += _check("quiet account: nothing now, three days before",
                    quiet["current"]["active_days"] == 0 and quiet["previous"]["active_days"] == 3)
    total += _check("a non-numeric sample_count is ignored, not an error",
                    quiet["previous"]["analyses"] == 1 and quiet["previous"]["samples_analysed"] == 0)
    total += _check("idle account has no last activity", rows["idle"]["last_active_at"] is None)

    admin = AuthContext(user_id="admin", is_admin=True, acting_user_id="rising")
    total += _check("admin acting for a user is tagged",
                    activity_actor_metadata(admin, "rising") == {"acting_admin_id": "admin"})
    total += _check("owner acting on own data is not tagged",
                    activity_actor_metadata(AuthContext(user_id="rising"), "rising") == {})

    log_user_activity_safely(user_id="idle", event_type="report", metadata={"sample_count": 2})
    with get_conn() as conn:
        rows = {row["user_id"]: row for row in list_account_engagement(conn, days=7)}
    total += _check("log_user_activity_safely writes on its own connection",
                    rows["idle"]["current"]["reports"] == 1)

    print("all passed" if not total else f"{total} failed")
    return total


if __name__ == "__main__":
    sys.exit(main())
