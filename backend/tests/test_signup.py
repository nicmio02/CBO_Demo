"""Checks for public sign-up: approval, invites, admin controls, email links, quota.

    CBC_TEST_DATABASE_URL=postgresql://... .venv/bin/python -m backend.tests.test_signup

Needs an empty, throwaway Postgres database: the schema is created in it and
every account table is emptied first. It refuses to run against the database in
CBC_DATABASE_URL. No mail is sent; the mail functions are replaced by a recorder.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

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
# Set before backend/.env is loaded, which never overrides what is already set.
os.environ["CBC_ENV"] = "test"
os.environ["CBC_ALLOW_LOCAL_AUTH"] = "0"
os.environ["CBC_LOCAL_JWT_SECRET"] = "signup-test-secret-0123456789abcdef"
os.environ["CBC_ADMIN_USER_IDS"] = "reserved@example.com"
os.environ["CBC_SMTP_HOST"] = "smtp.invalid"
os.environ["CBC_MAIL_FROM"] = "noreply@example.com"
os.environ["CBC_DAILY_PROCESS_QUOTA"] = "2"
os.environ["GEMINI_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.api import deps  # noqa: E402
from backend.app.api.routes import admin as admin_routes, auth  # noqa: E402
from backend.app.database import create_company_user, create_document, create_project, get_conn  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.security import hash_password  # noqa: E402

client = TestClient(app)
MAIL: list[tuple[str, str, str]] = []


def _record(kind):
    def send(to, token=None, settings=None):
        MAIL.append((kind, to, token or ""))
        return True
    return send


def _install_mail_recorder() -> None:
    auth.send_verification_mail = _record("verify")
    auth.send_password_reset_mail = _record("reset")
    auth.send_already_registered_mail = _record("exists")
    auth.send_signup_notice_mail = lambda to, **info: MAIL.append(("notice", to, info["email"])) or True
    admin_routes.send_account_approved_mail = lambda to, organisation, settings=None: (
        MAIL.append(("approved", to, organisation)) or True
    )


def _check(label: str, ok: bool) -> int:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return int(not ok)


def _reset_database() -> None:
    with get_conn() as conn:
        for table in (
            "user_agreements", "email_tokens", "company_invites", "app_settings",
            "processing_jobs", "documents", "samples", "user_activity_log", "app_users", "companies",
        ):
            conn.execute(f"DELETE FROM {table}")
        conn.execute(
            "INSERT INTO companies (id, name, created_at, updated_at) VALUES ('cbc', 'CBC', now(), now())"
        )
        conn.commit()
        create_company_user(
            conn,
            account_id="admin-1",
            company_id="cbc",
            username="admin@example.com",
            email="admin@example.com",
            password_hash=hash_password("admin-password"),
            is_admin=True,
            org_role="owner",
        )
    deps.forget_cached_account()


def _register(email, mode="organisation", **extra):
    name = email.split("@")[0].title()
    payload = {
        "display_name": name,
        "email": email,
        "password": "password-123",
        "mode": mode,
        "organisation_name": f"{name} Bagger" if mode == "organisation" else None,
        "accept_data_agreement": True,
        **extra,
    }
    return client.post("/api/auth/register", json=payload)


def _account_id(email):
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM app_users WHERE email = %s", (email,)).fetchone()
    return row["id"] if row else None


def _approve(state, email, company_id=None):
    body = {"company_id": company_id} if company_id else None
    return client.post(
        f"/api/admin/pending-accounts/{_account_id(email)}/approve",
        headers=_headers(state["admin"]),
        json=body,
    )


def _register_and_approve(state, email, **extra):
    _register(email, **extra)
    _approve(state, email)
    return _login(email).json()["access_token"]


def _login(email, password="password-123", **extra):
    return client.post("/api/auth/local/login", json={"email": email, "password": password, **extra})


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _get(path, token):
    deps.forget_cached_account()
    return client.get(path, headers=_headers(token))


def _invite_token(url: str) -> str:
    return urlparse(url).path.rsplit("/", 1)[-1]


def check_signup_and_invites(state: dict) -> int:
    failures = 0

    first = _login("admin@example.com", "admin-password")
    failures += _check(
        "an account without the data agreement is asked for it at login",
        first.status_code == 403 and first.json()["detail"] == auth.AGREEMENT_REQUIRED,
    )
    admin = _login("admin@example.com", "admin-password", accept_data_agreement=True)
    failures += _check("accepting it at login signs in", admin.status_code == 200)
    state["admin"] = admin.json()["access_token"]
    failures += _check(
        "and is remembered at the next login",
        _login("admin@example.com", "admin-password").status_code == 200,
    )

    refused = _register("nodata@example.com", accept_data_agreement=False)
    failures += _check("sign-up without the data agreement is refused", refused.status_code == 400)

    failures += _check(
        "a personal workspace can no longer be signed up for",
        _register("alex@example.com", mode="personal").status_code == 400,
    )
    MAIL.clear()
    alice = _register("alice@example.com")
    body = alice.json()
    failures += _check(
        "a sign-up waits for approval, without a session",
        alice.status_code == 201 and body["status"] == "pending_approval" and body["session"] is None,
    )
    failures += _check(
        "every admin is emailed about it, including addresses on the admin list",
        sorted(MAIL) == [("notice", "admin@example.com", "alice@example.com"),
                         ("notice", "reserved@example.com", "alice@example.com")],
    )
    failures += _check(
        "a pending account cannot sign in",
        _login("alice@example.com").status_code == 403,
    )
    pending = client.get("/api/admin/pending-accounts", headers=_headers(state["admin"])).json()
    failures += _check(
        "the admin sees it as a new organisation",
        [(p["email"], p["company_name"], p["new_organisation"]) for p in pending]
        == [("alice@example.com", "Alice Bagger", True)],
    )
    failures += _check(
        "a non-admin cannot approve",
        client.post(f"/api/admin/pending-accounts/{_account_id('alice@example.com')}/approve").status_code == 401,
    )
    MAIL.clear()
    approved = _approve(state, "alice@example.com")
    failures += _check(
        "approving lets it sign in and emails the person",
        approved.status_code == 200 and _login("alice@example.com").status_code == 200
        and MAIL == [("approved", "alice@example.com", "Alice Bagger")],
    )
    state["alice"] = _login("alice@example.com").json()["access_token"]
    org = _get("/api/organisation", state["alice"]).json()
    failures += _check(
        "it owns the organisation it named",
        org["kind"] == "organisation" and org["name"] == "Alice Bagger" and org["my_role"] == "owner"
        and len(org["members"]) == 1,
    )
    failures += _check(
        "approving it twice is refused",
        _approve(state, "alice@example.com").status_code == 404,
    )
    failures += _check(
        "the same address again is refused while verification is off",
        _register("ALICE@example.com").status_code == 409,
    )
    failures += _check(
        "an address on the admin list cannot be registered",
        _register("reserved@example.com").status_code == 409,
    )
    failures += _check(
        "the public company list is gone",
        client.get("/api/auth/companies").status_code in (404, 405),
    )

    state["olivia"] = _register_and_approve(state, "olivia@example.com", organisation_name="Acme Bagger")
    org = _get("/api/organisation", state["olivia"]).json()
    failures += _check(
        "an organisation sign-up owns a new organisation",
        org["kind"] == "organisation" and org["name"] == "Acme Bagger" and org["my_role"] == "owner",
    )

    created = client.post("/api/organisation/invites", headers=_headers(state["olivia"]))
    invite_token = _invite_token(created.json()["url"])
    info = client.get(f"/api/auth/invites/{invite_token}")
    failures += _check(
        "an invite link names its organisation",
        info.status_code == 200 and info.json()["company_name"] == "Acme Bagger",
    )
    with get_conn() as conn:
        stored = conn.execute("SELECT token_hash FROM company_invites").fetchone()["token_hash"]
    failures += _check("only the invite token's hash is stored", invite_token not in stored)

    mark = _register("mark@example.com", mode="invite", invite_token=invite_token)
    pending = client.get("/api/admin/pending-accounts", headers=_headers(state["admin"])).json()
    failures += _check(
        "an invite sign-up also waits, and the admin sees who invited it",
        mark.json()["status"] == "pending_approval"
        and [(p["company_name"], p["invited_by"], p["new_organisation"]) for p in pending]
        == [("Acme Bagger", "Olivia", False)],
    )
    _approve(state, "mark@example.com")
    state["mark"] = _login("mark@example.com").json()["access_token"]
    org = _get("/api/organisation", state["mark"]).json()
    failures += _check(
        "once approved it is a member of that organisation",
        mark.status_code == 201 and org["name"] == "Acme Bagger" and org["my_role"] == "member",
    )
    failures += _check(
        "a used invite cannot be used again",
        _register("eve@example.com", mode="invite", invite_token=invite_token).status_code == 400
        and client.get(f"/api/auth/invites/{invite_token}").status_code == 404,
    )
    failures += _check(
        "an invite token that never existed is refused",
        _register("eve@example.com", mode="invite", invite_token="made-up").status_code == 400,
    )

    member_invite = client.post("/api/organisation/invites", headers=_headers(state["mark"]))
    failures += _check("any member can invite", member_invite.status_code == 201)
    cancelled = client.delete(
        f"/api/organisation/invites/{member_invite.json()['invite']['id']}",
        headers=_headers(state["mark"]),
    )
    failures += _check(
        "and cancel an invite, which then stops working",
        cancelled.status_code == 204
        and client.get(f"/api/auth/invites/{_invite_token(member_invite.json()['url'])}").status_code == 404,
    )

    expiring = client.post("/api/organisation/invites", headers=_headers(state["olivia"])).json()
    with get_conn() as conn:
        conn.execute(
            "UPDATE company_invites SET expires_at = now() - interval '1 minute' WHERE id = %s",
            (expiring["invite"]["id"],),
        )
        conn.commit()
    failures += _check(
        "an expired invite is refused",
        client.get(f"/api/auth/invites/{_invite_token(expiring['url'])}").status_code == 404,
    )

    acme_id = org["id"]
    _register("dana@example.com", organisation_name="ACME bagger B.V.")
    pending = client.get("/api/admin/pending-accounts", headers=_headers(state["admin"])).json()
    failures += _check(
        "a new organisation resembling an existing one is shown next to it",
        [(c["id"], c["name"]) for c in pending[0]["similar_companies"]] == [(acme_id, "Acme Bagger")],
    )
    duplicate_id = pending[0]["company_id"]
    failures += _check(
        "approving into an organisation that does not exist is refused",
        _approve(state, "dana@example.com", company_id="no-such-company").status_code == 400,
    )
    _approve(state, "dana@example.com", company_id=acme_id)
    dana = _get("/api/organisation", _login("dana@example.com").json()["access_token"]).json()
    with get_conn() as conn:
        left = conn.execute("SELECT COUNT(*) AS n FROM companies WHERE id = %s", (duplicate_id,)).fetchone()["n"]
    failures += _check(
        "approving into the existing one makes it a member there and deletes the duplicate",
        dana["id"] == acme_id and dana["my_role"] == "member" and left == 0,
    )

    _register("fred@example.com", organisation_name="Dijkstra Grondwerk")
    _register("greta@example.com", organisation_name="Dijkstra Grondwerken")
    pending = client.get("/api/admin/pending-accounts", headers=_headers(state["admin"])).json()
    failures += _check(
        "an organisation that only a pending sign-up belongs to is not offered for another",
        [p["similar_companies"] for p in pending] == [[], []],
    )
    for email in ("fred@example.com", "greta@example.com"):
        client.post(f"/api/admin/pending-accounts/{_account_id(email)}/reject", headers=_headers(state["admin"]))

    olivia_id = next(m["id"] for m in _get("/api/organisation", state["olivia"]).json()["members"]
                     if m["email"] == "olivia@example.com")
    mark_id = next(m["id"] for m in org["members"] if m["email"] == "mark@example.com")
    failures += _check(
        "a member cannot remove the owner",
        client.delete(f"/api/organisation/members/{olivia_id}", headers=_headers(state["mark"])).status_code == 403,
    )
    failures += _check(
        "the owner can remove a member",
        client.delete(f"/api/organisation/members/{mark_id}", headers=_headers(state["olivia"])).status_code == 204,
    )
    members = _get("/api/organisation", state["olivia"]).json()["members"]
    mark_org = _get("/api/organisation", state["mark"]).json()
    failures += _check(
        "who keeps their account, in a personal workspace of their own",
        all(m["id"] != mark_id for m in members) and mark_org["kind"] == "personal",
    )

    agreements = client.put(
        "/api/account/agreements/contact", json={"contact": True}, headers=_headers(state["alice"])
    )
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT agreement, accepted FROM user_agreements a
            JOIN app_users u ON u.id = a.user_id
            WHERE u.email = 'alice@example.com' ORDER BY a.id
            """
        ).fetchall()
    failures += _check(
        "the contact agreement is optional and can be changed later, keeping the history",
        agreements.json()["contact"] is True
        and [(r["agreement"], r["accepted"]) for r in rows]
        == [("data", True), ("contact", False), ("contact", True)],
    )
    state["alice_id"] = _get("/api/organisation", state["alice"]).json()["members"][0]["id"]
    state["olivia_id"] = olivia_id
    return failures


def check_admin_controls(state: dict) -> int:
    failures = 0
    admin = _headers(state["admin"])
    alice_id = state["alice_id"]

    client.post(f"/api/admin/accounts/{alice_id}/pause", headers=admin)
    failures += _check(
        "a paused account loses access at once",
        _get("/api/organisation", state["alice"]).status_code == 401
        and _login("alice@example.com").status_code == 403,
    )
    client.post(f"/api/admin/accounts/{alice_id}/restore", headers=admin)
    failures += _check(
        "a restored account gets it back",
        _get("/api/organisation", state["alice"]).status_code == 200,
    )
    failures += _check(
        "a non-admin cannot pause anyone",
        client.post(f"/api/admin/accounts/{state['olivia_id']}/pause", headers=_headers(state["alice"])).status_code == 403,
    )
    failures += _check(
        "an admin cannot pause their own account",
        client.post("/api/admin/accounts/admin-1/pause", headers=admin).status_code == 400,
    )
    failures += _check(
        "an active account cannot be erased",
        client.request(
            "DELETE", f"/api/admin/accounts/{alice_id}", headers=admin,
            json={"confirm_email": "alice@example.com"},
        ).status_code == 400,
    )
    client.post(f"/api/admin/accounts/{alice_id}/remove", headers=admin)
    failures += _check(
        "a removed account loses access",
        _get("/api/organisation", state["alice"]).status_code == 401,
    )
    failures += _check(
        "erasing needs the account's email typed in",
        client.request(
            "DELETE", f"/api/admin/accounts/{alice_id}", headers=admin,
            json={"confirm_email": "someone@example.com"},
        ).status_code == 400,
    )
    erased = client.request(
        "DELETE", f"/api/admin/accounts/{alice_id}", headers=admin,
        json={"confirm_email": "alice@example.com"},
    )
    with get_conn() as conn:
        left = conn.execute(
            "SELECT COUNT(*) AS n FROM app_users WHERE email = 'alice@example.com'"
        ).fetchone()["n"]
        workspaces = conn.execute(
            "SELECT COUNT(*) AS n FROM companies WHERE name = 'Alice Bagger'"
        ).fetchone()["n"]
    failures += _check(
        "a removed account can be erased with the organisation it was the only member of",
        erased.status_code == 204 and left == 0 and workspaces == 0,
    )
    return failures


def check_email_verification(state: dict) -> int:
    failures = 0
    admin = _headers(state["admin"])
    switched = client.put("/api/admin/settings", json={"email_verification_required": True}, headers=admin)
    failures += _check(
        "the admin can switch verification on",
        switched.status_code == 200 and switched.json()["email_verification_required"] is True,
    )

    MAIL.clear()
    vera = _register("vera@example.com")
    failures += _check(
        "a new sign-up then has to confirm its email first",
        vera.status_code == 201 and vera.json()["status"] == "verify_email" and vera.json()["session"] is None
        and sorted(m[0] for m in MAIL) == ["notice", "notice", "verify"],
    )
    failures += _check(
        "and cannot sign in until it has",
        _login("vera@example.com").json().get("detail") == auth.EMAIL_NOT_VERIFIED,
    )

    MAIL.clear()
    taken = _register("olivia@example.com")
    failures += _check(
        "a taken address gets the same answer, and its owner gets an email",
        taken.status_code == 201 and taken.json()["status"] == "verify_email"
        and MAIL == [("exists", "olivia@example.com", "")],
    )
    failures += _check(
        "an account made while verification was off still signs in",
        _login("olivia@example.com").status_code == 200,
    )

    # Resending replaces the first link; the new one is the one to follow.
    MAIL.clear()
    client.post("/api/auth/resend-verification", json={"email": "vera@example.com"})
    vera_token = MAIL[-1][2] if MAIL else ""
    MAIL.clear()
    client.post("/api/auth/resend-verification", json={"email": "nobody@example.com"})
    failures += _check("resending for an unknown address sends nothing", MAIL == [])

    verified = client.post("/api/auth/verify-email", json={"token": vera_token})
    waiting = _login("vera@example.com")
    failures += _check(
        "the emailed link verifies the account, which then waits for approval",
        verified.status_code == 200 and waiting.status_code == 403
        and waiting.json()["detail"] != auth.EMAIL_NOT_VERIFIED,
    )
    _approve(state, "vera@example.com")
    failures += _check("and signs in once approved", _login("vera@example.com").status_code == 200)
    failures += _check(
        "and works only once",
        client.post("/api/auth/verify-email", json={"token": vera_token}).status_code == 400,
    )

    _register("wendy@example.com")
    _approve(state, "wendy@example.com")
    client.put("/api/admin/settings", json={"email_verification_required": False}, headers=admin)
    failures += _check(
        "switching verification off lets in anyone still waiting",
        _login("wendy@example.com").status_code == 200,
    )
    return failures


def check_password_reset(state: dict) -> int:
    failures = 0
    MAIL.clear()
    client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    failures += _check("a reset for an unknown address sends nothing", MAIL == [])
    answer = client.post("/api/auth/forgot-password", json={"email": "olivia@example.com"})
    failures += _check(
        "a reset for a known address answers the same and emails a link",
        answer.json() == {"ok": True} and [m[0] for m in MAIL] == ["reset"],
    )
    reset_token = MAIL[-1][2]
    old_session = _login("olivia@example.com").json()["access_token"]
    time.sleep(1.1)  # tokens carry whole seconds

    reset = client.post("/api/auth/reset-password", json={"token": reset_token, "password": "new-password-456"})
    failures += _check(
        "the link sets a new password",
        reset.status_code == 200 and _login("olivia@example.com", "new-password-456").status_code == 200,
    )
    failures += _check(
        "the old password stops working",
        _login("olivia@example.com").status_code == 401,
    )
    failures += _check(
        "sessions from before the reset stop working",
        _get("/api/organisation", old_session).status_code == 401,
    )
    failures += _check(
        "the link works only once",
        client.post("/api/auth/reset-password", json={"token": reset_token, "password": "another-789"}).status_code == 400,
    )
    state["olivia"] = _login("olivia@example.com", "new-password-456").json()["access_token"]
    return failures


def check_processing_quota(state: dict) -> int:
    with get_conn() as conn:
        create_document(
            conn,
            document_id="doc-1",
            user_id=state["olivia_id"],
            original_name="report.pdf",
            title="report",
            stored_path="/nonexistent/report.pdf",
            content_hash="hash-1",
            file_size=10,
        )
        # A PDF is only processed inside a project, so the quota is reached only with one.
        project = create_project(conn, user_id=state["olivia_id"], name="Quota")
        conn.execute(
            "UPDATE documents SET selected_pages = '[1]', project_id = %s WHERE id = 'doc-1'",
            (project["id"],),
        )
        for job_id in ("job-1", "job-2"):
            conn.execute(
                """
                INSERT INTO processing_jobs
                    (id, document_id, user_id, job_type, status, progress, created_at, updated_at)
                VALUES (%s, 'doc-1', %s, 'document_processing', 'completed', 100, now(), now())
                """,
                (job_id, state["olivia_id"]),
            )
        conn.commit()
    over = client.post("/api/documents/doc-1/process", headers=_headers(state["olivia"]))
    return _check(
        "processing beyond the daily quota is refused with 429",
        over.status_code == 429,
    )


def main() -> int:
    _install_mail_recorder()
    _reset_database()
    state: dict = {}
    total = 0
    for title, check in (
        ("Sign-up and invites", check_signup_and_invites),
        ("Admin account controls", check_admin_controls),
        ("Email verification switch", check_email_verification),
        ("Password reset", check_password_reset),
        ("Processing quota", check_processing_quota),
    ):
        print(f"\n{title}:")
        total += check(state)
    print("\n" + ("PASS  public sign-up holds" if not total else f"{total} FAILURE(S)"))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
