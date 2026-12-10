"""Checks for the own-norms Excel template: download, fill in, upload under any name.

    CBC_TEST_DATABASE_URL=postgresql://... .venv/bin/python -m backend.tests.test_norm_template

Needs an empty, throwaway Postgres database: the schema is created in it and
the account and norm tables are emptied first. It refuses to run against
the database in CBC_DATABASE_URL.
"""
from __future__ import annotations

import io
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
_UPLOADS = tempfile.TemporaryDirectory(prefix="cbc-norm-test-")
os.environ["CBC_DATABASE_URL"] = TEST_URL
# Set before backend/.env is loaded, which never overrides what is already set.
os.environ["CBC_ENV"] = "test"
os.environ["CBC_ALLOW_LOCAL_AUTH"] = "0"
os.environ["CBC_LOCAL_JWT_SECRET"] = "norm-test-secret-0123456789abcdef"
os.environ["CBC_UPLOAD_DIR"] = _UPLOADS.name
os.environ["GEMINI_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from backend.app.api import deps  # noqa: E402
from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import create_company_user, get_conn  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.security import hash_password  # noqa: E402
from backend.app.services.norm_template import (  # noqa: E402
    HELP_SHEET_NAME,
    OWN_MAX_COLUMN,
    OWN_MIN_COLUMN,
    SHEET_NAME,
    read_norm_template,
    write_norm_template,
)
from backend.app.services.norms import default_limits, load_criteria_rules  # noqa: E402
from pipeline.manual_input import TemplateError  # noqa: E402

client = TestClient(app)
RULES = load_criteria_rules(str(get_settings().cbc_rules_db_path))
# Defaults (8, 18), (None, 40) and (50, None) in the rules of 2026-12.
LUTUM = ("Landbouwgrond", "Lutum (fractie < 2um)")
SILT = ("Landbouwgrond", "Silt (2um < fractie < 63um)")
ZAND = ("Landbouwgrond", "Zand (63um < fractie < 2mm)")


def _check(label: str, ok: bool) -> int:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return int(not ok)


def _default(key: tuple[str, str]) -> tuple:
    return default_limits(next(r for r in RULES if (r["TargetName"], r["EigName"]) == key))


def _edit(content: bytes, edits: dict) -> bytes:
    """The workbook with {(target, parameter) or row number: (own min, own max)} written in."""
    wb = load_workbook(io.BytesIO(content))
    ws = wb[SHEET_NAME]
    for row in range(2, ws.max_row + 1):
        key = (ws.cell(row, 1).value, ws.cell(row, 2).value)
        for wanted in (key, row):
            if wanted in edits:
                low, high = edits[wanted]
                ws.cell(row, OWN_MIN_COLUMN).value = low
                ws.cell(row, OWN_MAX_COLUMN).value = high
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _row_of(content: bytes, key: tuple[str, str]) -> tuple[int, tuple]:
    ws = load_workbook(io.BytesIO(content))[SHEET_NAME]
    for row in range(2, ws.max_row + 1):
        if (ws.cell(row, 1).value, ws.cell(row, 2).value) == key:
            return row, (ws.cell(row, OWN_MIN_COLUMN).value, ws.cell(row, OWN_MAX_COLUMN).value)
    raise KeyError(key)


def _refused(content: bytes, *fragments: str) -> bool:
    try:
        read_norm_template(content, RULES)
    except TemplateError as exc:
        message = " ".join(exc.problems)
        return all(fragment in message for fragment in fragments)
    return False


def check_workbook() -> int:
    failures = 0
    fresh = write_norm_template(RULES)
    wb = load_workbook(io.BytesIO(fresh))
    ws = wb[SHEET_NAME]
    own = [ws.cell(row, column).value for row in range(2, ws.max_row + 1) for column in (OWN_MIN_COLUMN, OWN_MAX_COLUMN)]
    failures += _check("every criterion has a row", ws.max_row - 1 == len(RULES))
    failures += _check("the own-limit columns start empty", all(value is None for value in own))
    failures += _check("an unchanged fresh template gives no own norms", read_norm_template(fresh, RULES) == [])
    failures += _check("the defaults are as this test assumes",
                       (_default(LUTUM), _default(SILT), _default(ZAND)) == ((8.0, 18.0), (None, 40.0), (50.0, None)))

    help_text = " ".join(str(cell.value) for cell in wb[HELP_SHEET_NAME]["A"] if cell.value)
    failures += _check("the explanation is the first tab and opens first",
                       wb.sheetnames[0] == HELP_SHEET_NAME and wb.active.title == HELP_SHEET_NAME)
    failures += _check("only the explanation tab is selected", not ws.sheet_view.tabSelected)
    failures += _check("the explanation is in Dutch and English",
                       "Een lege cel betekent" in help_text and "An empty cell means the default" in help_text)

    with_no_limit = _edit(fresh, {LUTUM: (5, None), SILT: (2, "geen")})
    back = {(o.target, o.parameter): (o.min, o.max) for o in read_norm_template(with_no_limit, RULES)}
    failures += _check("an own limit beside an empty side, and 'geen' as no limit, are read",
                       back == {LUTUM: (5.0, 18.0), SILT: (2.0, None)})

    edited = _edit(fresh, {ZAND: ("45,5", None), LUTUM: (None, 20), SILT: (None, 40)})
    back = {(o.target, o.parameter): (o.min, o.max) for o in read_norm_template(edited, RULES)}
    failures += _check(
        "a comma decimal is read, an empty side is the standard, a value equal to the standard is no own norm",
        back == {ZAND: (45.5, None), LUTUM: (8.0, 20.0)},
    )

    lutum_row = _row_of(fresh, LUTUM)[0]
    failures += _check("minimum above maximum is refused with its row",
                       _refused(_edit(fresh, {LUTUM: (30, None)}), f"Rij {lutum_row}", "groter dan het maximum"))
    failures += _check("text that is not a number is refused",
                       _refused(_edit(fresh, {LUTUM: ("veel", None)}), f"Rij {lutum_row}, Eigen min", "'veel'"))
    failures += _check("a negative number is refused", _refused(_edit(fresh, {LUTUM: (-1, None)}), "0 of meer"))
    failures += _check("no limit on both sides is refused",
                       _refused(_edit(fresh, {LUTUM: ("geen", "GEEN")}), "minstens één grens"))

    wb = load_workbook(io.BytesIO(fresh))
    wb[SHEET_NAME].cell(2, 2).value = "Iets anders"
    buffer = io.BytesIO()
    wb.save(buffer)
    failures += _check("a renamed criterion is refused", _refused(buffer.getvalue(), "Rij 2", "onbekend criterium"))
    failures += _check("a file that is not Excel is refused", _refused(b"%PDF-1.4 not a workbook", "geen leesbaar Excel"))
    return failures


def _reset_database() -> None:
    with get_conn() as conn:
        for table in ("user_agreements", "user_activity_log", "user_norm_overrides", "app_users", "companies"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("INSERT INTO companies (id, name, created_at, updated_at) VALUES ('co-1', 'Co', now(), now())")
        conn.commit()
        create_company_user(
            conn, account_id="user-1", company_id="co-1", username="user", email="user@example.com",
            password_hash=hash_password("password-123"),
        )
    deps.forget_cached_account()


def _headers() -> dict:
    response = client.post(
        "/api/auth/local/login",
        json={"email": "user@example.com", "password": "password-123", "accept_data_agreement": True},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _upload(headers: dict, content: bytes, name: str):
    return client.post(
        "/api/norms/template",
        headers=headers,
        files={"file": (name, content, "application/octet-stream")},
    )


def check_api() -> int:
    _reset_database()
    headers = _headers()
    failures = 0
    download = client.get("/api/norms/template", headers=headers)
    failures += _check("the template downloads", download.status_code == 200 and download.content[:2] == b"PK")

    filled = _edit(download.content, {LUTUM: (5, None)})
    first = _upload(headers, filled, "mijn normen (kopie 2).xlsx")
    saved = [(row["target"], row["parameter"], row["min"], row["max"]) for row in first.json()] if first.status_code == 200 else first.text
    failures += _check("an upload under any file name saves the own norms", saved == [(*LUTUM, 5.0, 18.0)])
    again = _upload(headers, filled, "mijn normen (kopie 2).xlsx")
    failures += _check("the same file and name can be uploaded again", again.status_code == 200)
    listed = client.get("/api/norms", headers=headers).json()
    failures += _check("the saved norms list shows it", [(r["parameter"], r["min"]) for r in listed] == [(LUTUM[1], 5.0)])
    redownload = client.get("/api/norms/template", headers=headers).content
    failures += _check("a new download stays empty although an own norm is saved", _row_of(redownload, LUTUM)[1] == (None, None))

    cleared = _upload(headers, _edit(redownload, {LUTUM: (None, None)}), "leeg.xlsx")
    failures += _check("emptying the row puts the standard back", cleared.status_code == 200 and cleared.json() == [])

    wrong = _upload(headers, _edit(redownload, {LUTUM: (30, None)}), "fout.xlsx")
    failures += _check("a mistake is refused with 422 and its row", wrong.status_code == 422 and "Rij" in wrong.json()["detail"])
    failures += _check("a refused upload changes nothing", client.get("/api/norms", headers=headers).json() == [])
    every_row_wrong = _edit(redownload, {row: ("x", None) for row in range(2, len(RULES) + 2)})
    many = _upload(headers, every_row_wrong, "fout.xlsx")
    failures += _check("a long list of mistakes is shortened",
                       many.status_code == 422 and f"En nog {len(RULES) - 10} andere." in many.json()["detail"])
    failures += _check("an empty file is refused", _upload(headers, b"", "leeg.xlsx").status_code == 400)
    failures += _check("a file over 2 MB is refused",
                       _upload(headers, b"x" * (2 * 1024 * 1024 + 1), "groot.xlsx").status_code == 413)
    return failures


def main() -> int:
    total = 0
    for title, check in (("Workbook", check_workbook), ("API", check_api)):
        print(f"\n{title}:")
        total += check()
    print("\n" + ("PASS  the norm template holds" if not total else f"{total} FAILURE(S)"))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
