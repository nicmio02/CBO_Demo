"""AI checks: Gemini's advice for the admin, never a change to a value.

  new_format   after an upload that is new or odd (pipeline/ai_crosscheck.py
               crosscheck_reasons), Gemini reads the document independently and
               its reading is compared with what the parser stored.
  spot_check   the same check on a few random recent documents, once a day.
  daily_report the Gemini health check, plain statistics, and a short summary
               Gemini writes from those numbers. Emailed to the admins when
               something needs attention, and on Mondays when all is fine.

Results must be reproducible and explainable to clients, so nothing here
writes to extracted_parameters, scored_parameters or value_provenance. An admin
acts on a finding through data/rules/, a value correction, or a parser.
"""
from __future__ import annotations

from datetime import datetime
import threading
import time
from zoneinfo import ZoneInfo

from backend.app.core.config import Settings, get_settings
from backend.app.database import (
    ai_calls_last_24h,
    ai_fingerprint_seen,
    ai_spot_check_candidates,
    ai_system_stats,
    finish_ai_check,
    get_conn,
    get_document_extracted_rows,
    insert_ai_check,
    last_ai_check_at,
    remember_ai_fingerprint,
)
from backend.app.services.mail import send_mail
from pipeline.ai_crosscheck import (
    crosscheck_reasons,
    is_flagged,
    layout_fingerprint,
    run_crosscheck,
    suggest_aliases,
    summarise,
    unknown_names,
)
from pipeline.llm_config import health_check, model_lite
from pipeline.smart_parser_two_pass import get_pdf_text_layout

LOCAL_TZ = ZoneInfo("Europe/Amsterdam")
SPOT_CHECK_DAYS = 14
_SCHEDULER_LOCK_ID = 43821762
_HEALTH_CACHE_SECONDS = 600
_health_cache: dict = {"at": 0.0, "result": None}


# ── One document ────────────────────────────────────────────────────────────

def _budget_left(settings: Settings) -> int:
    with get_conn(settings) as conn:
        return settings.ai_daily_call_budget - ai_calls_last_24h(conn)


def _document_pages(stored_path: str, selected_pages) -> tuple[list[str], list[int]]:
    pages = get_pdf_text_layout(stored_path)
    numbers = [int(n) for n in (selected_pages or []) if 1 <= int(n) <= len(pages)]
    numbers = numbers or list(range(1, len(pages) + 1))
    return [pages[n - 1] for n in numbers], numbers


def _document_format(rows: list[dict]) -> str:
    formats = [r.get("source_format") for r in rows if r.get("source_format")]
    return max(set(formats), key=formats.count) if formats else "none"


def _first_rows_per_name(rows: list[dict], names: list[str]) -> list[dict]:
    wanted, out = set(names), []
    for row in rows:
        name = str(row.get("parameter", "")).strip()
        if name in wanted:
            out.append(row)
            wanted.discard(name)
    return out


def _run_check(
    check_id: str,
    *,
    stored_path: str,
    selected_pages,
    parser_rows: list[dict],
    settings: Settings,
) -> dict:
    """Cross-check one document and store the result on check_id. Never raises."""
    outcome = {"check_id": check_id, "status": "error"}

    def finish(**fields) -> dict:
        with get_conn(settings) as conn:
            finish_ai_check(conn, check_id, **fields)
        outcome.update({k: fields.get(k) for k in ("status", "error")})
        return outcome

    if not settings.gemini_key:
        return finish(status="error", error="No Gemini API key configured (GEMINI_KEY).")
    if _budget_left(settings) < 1:
        return finish(status="skipped_budget",
                      error=f"Daily AI call budget ({settings.ai_daily_call_budget}) used up.")
    try:
        texts, numbers = _document_pages(stored_path, selected_pages)
        result = run_crosscheck(texts, parser_rows, numbers, settings.gemini_key)
    except Exception as exc:
        return finish(status="error", calls=int(getattr(exc, "attempts", 0) or 1),
                      error=f"{type(exc).__name__}: {exc}"[:500])

    calls = result.pop("calls", 1)
    # Unknown names the parser stored, plus those only Gemini saw (a new lab's
    # whole vocabulary, when no parser could read it).
    ai_seen = [{"parameter": e["parameter"], "value": e["ai_value"], "unit": e["unit"]}
               for e in result.get("examples", []) if e["kind"] == "ai_only_unknown"]
    candidates = parser_rows + ai_seen
    names = unknown_names(r.get("parameter") for r in candidates)
    suggestions, suggestion_error = [], None
    if names and _budget_left(settings) - calls >= 1:
        try:
            suggestions = suggest_aliases(_first_rows_per_name(candidates, names), settings.gemini_key)
        except Exception as exc:
            suggestion_error = f"{type(exc).__name__}: {exc}"[:300]
        calls += 1

    # A suggestion that maps to a canonical means we may be dropping a value we
    # could score; a name Gemini can't place either is just not in scope.
    flagged = is_flagged(result) or any(s.get("canonical") for s in suggestions)
    summary = {**result, "unknown_names": names, "alias_suggestions": suggestions,
               "alias_suggestion_error": suggestion_error}
    finish(status="flagged" if flagged else "ok", model=result.get("model"),
           calls=calls, summary=summary)
    outcome.update({"counts": result.get("counts"), "agreement_rate": result.get("agreement_rate"),
                    "unknown_names": names[:10]})
    return outcome


def check_document(
    *,
    user_id: str,
    document_id: str,
    run_id: str | None,
    stored_path: str,
    selected_pages,
    parser_routes: list[str],
    extracted_rows: list[dict],
) -> None:
    """After an upload: run a new_format check when the document is new or odd."""
    settings = get_settings()
    if not settings.ai_checks_enabled:
        return
    names = [r.get("parameter") for r in extracted_rows]
    fmt = _document_format(extracted_rows)
    fingerprint = layout_fingerprint(fmt, names)
    with get_conn(settings) as conn:
        is_new = not ai_fingerprint_seen(conn, fingerprint)
    reasons = crosscheck_reasons(
        parser_routes, extracted_rows, fingerprint_is_new=is_new,
        min_params_per_sample=settings.ai_min_params_per_sample,
    )
    if not reasons:
        return
    with get_conn(settings) as conn:
        check_id = insert_ai_check(conn, kind="new_format", document_id=document_id,
                                   run_id=run_id, reasons=reasons)
    outcome = _run_check(check_id, stored_path=stored_path, selected_pages=selected_pages,
                         parser_rows=extracted_rows, settings=settings)
    # Remembered only once actually checked, so a skipped check is retried on
    # the next document with the same layout.
    if is_new and outcome["status"] in ("ok", "flagged"):
        with get_conn(settings) as conn:
            remember_ai_fingerprint(conn, fingerprint=fingerprint, fmt=fmt,
                                    unknown_names=unknown_names(names), document_id=document_id)


def schedule_document_check(**kwargs) -> None:
    """check_document on its own thread, so the upload never waits on Gemini."""
    def target() -> None:
        try:
            check_document(**kwargs)
        except Exception as exc:
            print(f"AI check for document {kwargs.get('document_id')} failed: "
                  f"{type(exc).__name__}: {exc}")

    try:
        threading.Thread(target=target, daemon=True).start()
    except Exception as exc:
        print(f"Could not start AI check thread: {exc}")


# ── Daily spot check and report ─────────────────────────────────────────────

def cached_health(settings: Settings | None = None, *, refresh: bool = False) -> dict:
    """health_check at most every ten minutes; it makes one Gemini call."""
    settings = settings or get_settings()
    now = time.monotonic()
    if refresh or _health_cache["result"] is None or now - _health_cache["at"] > _HEALTH_CACHE_SECONDS:
        _health_cache["result"] = health_check(settings.gemini_key or None)
        _health_cache["at"] = now
    return dict(_health_cache["result"], checked_seconds_ago=int(now - _health_cache["at"]))


def last_health() -> dict | None:
    """The last cached health check, without making a call."""
    return _health_cache["result"]


def run_spot_check(triggered_by: str = "schedule") -> str:
    """Health check, random document checks, statistics and a summary, stored
    as one daily_report row (plus a spot_check row per document)."""
    settings = get_settings()
    with get_conn(settings) as conn:
        report_id = insert_ai_check(conn, kind="daily_report", reasons=[triggered_by])

    health = cached_health(settings, refresh=True)
    calls = 1 if health["key_present"] else 0
    checks: list[dict] = []
    if health["reachable"] and settings.ai_spotcheck_docs > 0:
        with get_conn(settings) as conn:
            candidates = ai_spot_check_candidates(conn, days=SPOT_CHECK_DAYS,
                                                  limit=settings.ai_spotcheck_docs)
        for candidate in candidates:
            with get_conn(settings) as conn:
                rows = get_document_extracted_rows(conn, candidate["document_id"])
                check_id = insert_ai_check(conn, kind="spot_check",
                                           document_id=candidate["document_id"],
                                           run_id=candidate["run_id"], reasons=["random"])
            outcome = _run_check(check_id, stored_path=candidate["stored_path"],
                                 selected_pages=candidate["selected_pages"],
                                 parser_rows=rows, settings=settings)
            checks.append({"document_id": candidate["document_id"], **outcome})

    with get_conn(settings) as conn:
        stats = ai_system_stats(conn)

    narrative, narrative_error = None, None
    if health["reachable"] and _budget_left(settings) >= 1:
        try:
            narrative = summarise(stats, checks, settings.gemini_key)
            calls += 1
        except Exception as exc:
            narrative_error = f"{type(exc).__name__}: {exc}"[:300]

    needs_attention = bool(
        not health["reachable"]
        or health["models_missing"]
        or any(c.get("status") == "flagged" for c in checks)
        or stats["runs_by_status"].get("failed")
        or stats["parser_errors"]
        or any(route.endswith("_flagged") for route in stats["parser_routes"])
    )
    status = "error" if not health["key_present"] else ("flagged" if needs_attention else "ok")
    summary = {"health": health, "stats": stats, "checks": checks,
               "narrative_error": narrative_error, "triggered_by": triggered_by}
    summary["emailed_to"] = _email_report(status, narrative, summary, settings)
    with get_conn(settings) as conn:
        finish_ai_check(conn, report_id, status=status, model=model_lite(), calls=calls,
                        summary=summary, narrative=narrative,
                        error=health.get("error") if not health["reachable"] else None)
    return report_id


def _report_recipients(settings: Settings) -> list[str]:
    return list(settings.ai_report_emails) or [a for a in settings.admin_user_ids if "@" in a]


def _email_report(status: str, narrative: str | None, summary: dict, settings: Settings) -> list[str]:
    """Email when something needs attention, or on Mondays as an all-fine digest."""
    if status == "ok" and datetime.now(LOCAL_TZ).weekday() != 0:
        return []
    recipients = _report_recipients(settings)
    if not recipients:
        return []
    health = summary["health"]
    lines = [
        f"AI check status: {status.upper()}",
        "",
        narrative or "(No AI summary: " + (summary.get("narrative_error") or health.get("error")
                                           or "Gemini unavailable") + ")",
        "",
        f"Gemini reachable: {'yes' if health['reachable'] else 'no'}"
        + (f"; models no longer offered: {', '.join(health['models_missing'])}"
           if health["models_missing"] else ""),
        f"Documents checked: {len(summary['checks'])}",
    ]
    for check in summary["checks"]:
        lines.append(f"  - {check['document_id']}: {check.get('status')}"
                     + (f" {check.get('counts')}" if check.get("counts") else ""))
    lines += ["", "AI advice only: no value has been changed. Details: "
              f"{settings.public_url} → Admin → AI checks"]
    subject = ("[CBC] AI check needs attention" if status != "ok"
               else "[CBC] Weekly AI check: all fine")
    return [to for to in recipients if send_mail(to, subject, "\n".join(lines), settings)]


def _maybe_run_daily(settings: Settings) -> None:
    now = datetime.now(LOCAL_TZ)
    if now.hour < settings.ai_spotcheck_hour:
        return
    with get_conn(settings) as conn:
        # One process at a time, should the backend ever run several workers.
        locked = conn.execute("SELECT pg_try_advisory_lock(%s) AS locked",
                              (_SCHEDULER_LOCK_ID,)).fetchone()["locked"]
        if not locked:
            return
        try:
            last = last_ai_check_at(conn, "daily_report")
            conn.commit()
            if last is None or last.astimezone(LOCAL_TZ).date() < now.date():
                run_spot_check("schedule")
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_SCHEDULER_LOCK_ID,))
            conn.commit()


def start_scheduler() -> None:
    """Daemon thread that runs the daily spot check once a day after
    CBC_AI_SPOTCHECK_HOUR. The last run is read from ai_checks, so a restart
    does not run it twice."""
    settings = get_settings()
    if not settings.ai_checks_enabled:
        return

    def loop() -> None:
        time.sleep(60)
        while True:
            try:
                _maybe_run_daily(settings)
            except Exception as exc:
                print(f"AI spot check scheduler: {type(exc).__name__}: {exc}")
            time.sleep(600)

    threading.Thread(target=loop, name="ai-spot-check", daemon=True).start()
