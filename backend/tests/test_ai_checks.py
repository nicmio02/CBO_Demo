"""Checks for the AI checks service (backend/app/services/ai_checks.py).

    CBC_TEST_DATABASE_URL=postgresql://... .venv/bin/python -m backend.tests.test_ai_checks

Needs an empty, throwaway Postgres database: the schema is created in it and
every table this test touches is emptied first. It refuses to run against the
database in CBC_DATABASE_URL. Gemini is never called: the model calls are
replaced by stubs.
"""
from __future__ import annotations

from datetime import datetime, timezone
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
os.environ.update({
    "CBC_DATABASE_URL": TEST_URL,
    "GEMINI_KEY": "stub-key",
    "CBC_AI_CHECKS": "1",
    "CBC_AI_DAILY_CALL_BUDGET": "6",
    "CBC_AI_SPOTCHECK_DOCS": "2",
    "CBC_AI_SPOTCHECK_HOUR": "0",
    "CBC_AI_REPORT_EMAILS": "ops@example.com",
})

import fitz  # noqa: E402

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import get_conn, insert_ai_check, finish_ai_check  # noqa: E402
from backend.app.services import ai_checks  # noqa: E402

KNOWN = ["Droge stof", "Lutum", "Organische stof", "Zink", "Koper", "Lood"]
sent_mail: list[tuple[str, str]] = []
crosscheck_calls: list[int] = []


def _check(label: str, ok: bool, detail: str = "") -> int:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail and not ok else ""))
    return int(not ok)


def _stub_crosscheck(pages, parser_rows, page_numbers=None, api_key=None):
    crosscheck_calls.append(len(parser_rows))
    return {"counts": {"agree": 5, "value_differs": 1, "parser_missing": 0, "ai_missing": 0,
                       "ai_only_unknown": 0},
            "agreement_rate": 0.83, "samples": {"parser": 1, "ai": 1, "shared": 1},
            "examples": [], "model": "stub-flash", "calls": 1}


def _install_stubs() -> None:
    ai_checks.run_crosscheck = _stub_crosscheck
    ai_checks.suggest_aliases = lambda rows, key=None: []
    ai_checks.summarise = lambda stats, checks, key=None: "Overall status: needs attention."
    ai_checks.health_check = lambda key=None: {
        "key_present": True, "reachable": True, "models": {}, "models_missing": [], "error": None}
    ai_checks.send_mail = lambda to, subject, body, settings=None: sent_mail.append((to, subject)) or True


def _pdf(directory: str) -> str:
    path = os.path.join(directory, "doc.pdf")
    doc = fitz.open()
    doc.new_page().insert_text((50, 72), "Analyserapport\nDroge stof 60 %", fontsize=10)
    doc.save(path)
    doc.close()
    return path


def _seed(conn, pdf_path: str) -> list[dict]:
    for table in ("ai_checks", "ai_layout_fingerprints", "extracted_parameters", "processing_runs", "documents"):
        conn.execute(f"DELETE FROM {table}")
    now = datetime.now(timezone.utc)
    rows = [{"sample_id": "S1", "parameter": p, "value": "1", "unit": "%", "source_format": "aquon"}
            for p in KNOWN]
    for doc_id in ("doc-1", "doc-2"):
        conn.execute(
            """
            INSERT INTO documents (id, user_id, original_name, title, stored_path, content_hash,
                                   file_size, status, created_at, updated_at)
            VALUES (%s, 'u1', 'doc.pdf', %s, %s, %s, 1, 'processed', %s, %s)
            """,
            (doc_id, doc_id, pdf_path, doc_id, now, now),
        )
        for r in rows:
            conn.execute(
                """
                INSERT INTO extracted_parameters (document_id, user_id, sample_id, parameter, value, unit,
                                                  source_format, created_at)
                VALUES (%s, 'u1', %s, %s, %s, %s, %s, %s)
                """,
                (doc_id, r["sample_id"], r["parameter"], r["value"], r["unit"], r["source_format"], now),
            )
    conn.commit()
    return rows


def _checks(kind: str | None = None) -> list[dict]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM ai_checks WHERE (%s::text IS NULL OR kind = %s) ORDER BY created_at",
            (kind, kind)).fetchall()]


def _extracted_count() -> int:
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM extracted_parameters").fetchone()["n"]


def main() -> int:
    _install_stubs()
    settings = get_settings()
    total = 0
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = _pdf(tmp)
        with get_conn() as conn:
            rows = _seed(conn, pdf_path)
        before = _extracted_count()

        def upload(doc_id: str, routes: list[str]) -> None:
            ai_checks.check_document(user_id="u1", document_id=doc_id, run_id=None, stored_path=pdf_path,
                                     selected_pages=None, parser_routes=routes, extracted_rows=rows)

        print("After an upload:")
        upload("doc-1", ["deterministic_success"])
        checks = _checks("new_format")
        total += _check("a first-seen layout gets a new_format check",
                        len(checks) == 1 and checks[0]["reasons"] == ["new_layout"], str(checks))
        total += _check("a difference marks it flagged, with the model and call count",
                        checks and checks[0]["status"] == "flagged" and checks[0]["model"] == "stub-flash"
                        and checks[0]["calls"] == 1)
        total += _check("the stored extraction is untouched", _extracted_count() == before)

        upload("doc-2", ["deterministic_success"])
        total += _check("the same layout again is not re-checked", len(_checks("new_format")) == 1)

        upload("doc-2", ["unknown_format_flagged"])
        total += _check("an unreadable certificate is always checked", len(_checks("new_format")) == 2)

        print("\nBudget:")
        with get_conn() as conn:
            spent = insert_ai_check(conn, kind="new_format")
            finish_ai_check(conn, spent, status="ok", calls=settings.ai_daily_call_budget)
        calls_before = len(crosscheck_calls)
        upload("doc-2", ["deterministic_error_flagged"])
        last = _checks("new_format")[-1]
        total += _check("over budget, the check is skipped without calling Gemini",
                        last["status"] == "skipped_budget" and len(crosscheck_calls) == calls_before,
                        last["status"])
        with get_conn() as conn:
            conn.execute("DELETE FROM ai_checks WHERE id = %s", (spent,))
            conn.commit()

        print("\nDaily spot check:")
        with get_conn() as conn:
            conn.execute("DELETE FROM ai_checks WHERE document_id = 'doc-2'")
            conn.commit()
        report_id = ai_checks.run_spot_check("manual")
        reports = _checks("daily_report")
        spots = _checks("spot_check")
        total += _check("one daily_report is stored with the summary",
                        len(reports) == 1 and reports[0]["id"] == report_id
                        and reports[0]["narrative"] == "Overall status: needs attention.")
        total += _check("only documents not yet checked are spot-checked",
                        [s["document_id"] for s in spots] == ["doc-2"], str([s["document_id"] for s in spots]))
        total += _check("a flagged report is emailed to the admins",
                        reports and reports[0]["status"] == "flagged"
                        and sent_mail == [("ops@example.com", "[CBC] AI check needs attention")],
                        str(sent_mail))
        total += _check("the stored extraction is still untouched", _extracted_count() == before)

        print("\nScheduler:")
        ai_checks._maybe_run_daily(settings)
        total += _check("it does not run twice on one day", len(_checks("daily_report")) == 1)
        with get_conn() as conn:
            conn.execute("DELETE FROM ai_checks WHERE kind = 'daily_report'")
            conn.commit()
        with get_conn() as holder:
            holder.execute("SELECT pg_advisory_lock(%s)", (ai_checks._SCHEDULER_LOCK_ID,))
            ai_checks._maybe_run_daily(settings)
            total += _check("it waits while another process holds the lock", len(_checks("daily_report")) == 0)
            holder.execute("SELECT pg_advisory_unlock(%s)", (ai_checks._SCHEDULER_LOCK_ID,))
        ai_checks._maybe_run_daily(settings)
        total += _check("it runs once the lock is free", len(_checks("daily_report")) == 1)

    print("all passed" if not total else f"{total} failed")
    return total


if __name__ == "__main__":
    sys.exit(main())
