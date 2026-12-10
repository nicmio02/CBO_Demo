"""Checks for the AI checks: Gemini only checks, never produces a value.

    .venv/bin/python -m pipeline.tests.test_ai_checks

Gemini is never called: every model call is replaced by a stub.
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import fitz  # noqa: E402
import pandas as pd  # noqa: E402

from pipeline import ai_crosscheck, llm_config  # noqa: E402
from pipeline.parsers import parser_llm_fallback  # noqa: E402
from pipeline.smart_parser_two_pass import process_generic_report  # noqa: E402

failures = 0


def check(ok: bool, label: str, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail and not ok else ""))
    failures += not ok


def _unknown_lab_pdf(directory: str) -> str:
    path = os.path.join(directory, "unknown_lab.pdf")
    doc = fitz.open()
    page = doc.new_page()
    text = (
        "Nieuw Lab BV - Analyserapport 2026-001\n"
        "Monsternummer  NL-0001\n"
        "Droge stof           62.1   %\n"
        "Lutum                12.4   % ds\n"
        "Organische stof       4.2   % ds\n"
        "Zink                  81    mg/kg ds\n"
    )
    page.insert_text((50, 72), text, fontsize=10)
    doc.save(path)
    doc.close()
    return path


def check_unknown_format_is_flagged_not_extracted() -> None:
    def no_ai(*_args, **_kwargs):
        raise AssertionError("extraction called Gemini")

    original = parser_llm_fallback.extract_with_llm
    parser_llm_fallback.extract_with_llm = no_ai
    events: list[tuple] = []
    try:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            df = process_generic_report(
                _unknown_lab_pdf(tmp),
                telemetry=lambda stage, kind, label, meta=None, ms=None: events.append((stage, kind, label)),
            )
        error = None
    except AssertionError as exc:
        df, error = None, str(exc)
    finally:
        parser_llm_fallback.extract_with_llm = original

    check(error is None, "extraction of an unknown format never calls Gemini", error or "")
    check(df is not None and df.empty, "an unknown format yields no rows")
    routes = [label for stage, kind, label in events if stage == "parser_route" and kind == "route"]
    check(routes == ["unknown_format_flagged"], "its certificate is flagged for an AI check", str(routes))


def check_compare() -> None:
    parser = [
        {"sample_id": "MV01", "parameter": "Droge stof", "value": "62.1", "unit": "%"},
        {"sample_id": "MV01", "parameter": "Lutum", "value": "12.4", "unit": "%"},
        {"sample_id": "MV01", "parameter": "Zink", "value": "81", "unit": "mg/kg"},
    ]
    ai = [
        {"sample_id": "MV 01", "parameter": "droge stof", "value": "62,1", "unit": "%"},   # same
        {"sample_id": "MV01", "parameter": "Lutum", "value": "12.45", "unit": "%"},        # within 1%
        {"sample_id": "MV01", "parameter": "Zink", "value": "<81", "unit": "mg/kg"},       # differs
        {"sample_id": "MV01", "parameter": "Organische stof", "value": "4.2", "unit": "%"},
        {"sample_id": "MV01", "parameter": "Totally New Thing", "value": "1", "unit": "-"},
    ]
    result = ai_crosscheck.compare(parser, ai)
    counts = result["counts"]
    check(counts["agree"] == 2, "equal and near-equal values agree (comma, case, spacing ignored)", str(counts))
    check(counts["value_differs"] == 1, "a detection-limit mismatch is a difference", str(counts))
    check(counts["parser_missing"] == 1, "a scored parameter only Gemini saw is parser_missing", str(counts))
    check(counts["ai_only_unknown"] == 1, "an unknown name only Gemini saw is informational", str(counts))
    check(result["examples"][0]["kind"] == "value_differs", "differences are listed first")
    check(ai_crosscheck.is_flagged(result), "such a comparison is flagged")

    clean = ai_crosscheck.compare(parser, parser)
    check(not ai_crosscheck.is_flagged(clean) and clean["agreement_rate"] == 1.0,
          "identical readings are not flagged", str(clean["counts"]))

    single = ai_crosscheck.compare(parser[:1], [dict(ai[0], sample_id="25-105854")])
    check(single["counts"]["agree"] == 1, "one sample per side under different ids is aligned",
          str(single["counts"]))


def check_reasons_and_fingerprint() -> None:
    rows = [{"sample_id": "S1", "parameter": "Droge stof", "value": "60", "unit": "%"}]
    reasons = ai_crosscheck.crosscheck_reasons(
        ["deterministic_success", "deterministic_empty_flagged"], rows, fingerprint_is_new=True,
    )
    check(reasons == ["parser_empty", "low_yield", "new_layout"], "reasons are collected", str(reasons))
    check(ai_crosscheck.crosscheck_reasons(["unknown_format_flagged"], [], fingerprint_is_new=False)
          == ["unknown_format"], "an unknown format is always a reason")
    full = [{"sample_id": "S1", "parameter": p, "value": "1", "unit": "%"}
            for p in ("Droge stof", "Lutum", "Organische stof", "Zink", "Koper", "Lood")]
    check(ai_crosscheck.crosscheck_reasons(["deterministic_success"], full, fingerprint_is_new=False) == [],
          "a normal, known document needs no check")

    a = ai_crosscheck.layout_fingerprint("aquon", ["Droge stof", "Weird Param"])
    b = ai_crosscheck.layout_fingerprint("aquon", ["Lutum", "weird param", "Droge stof"])
    c = ai_crosscheck.layout_fingerprint("aquon", ["Droge stof", "Another Param"])
    check(a == b, "known names don't change the fingerprint")
    check(a != c, "a new unknown name changes the fingerprint")


def check_run_crosscheck_uses_ai_only_for_advice() -> None:
    ai_df = pd.DataFrame([{"sample_id": "S1", "parameter": "Droge stof", "value": "60", "unit": "%"}])
    original = parser_llm_fallback.extract_with_llm
    parser_llm_fallback.extract_with_llm = lambda pages, key=None: (
        ai_df, {"model_used": "stub", "attempts": 2, "truncated": False})
    try:
        parser_rows = [{"sample_id": "S1", "parameter": "Droge stof", "value": "61", "unit": "%"}]
        result = ai_crosscheck.run_crosscheck(["Droge stof 60 % mg/kg"], parser_rows)
    finally:
        parser_llm_fallback.extract_with_llm = original
    check(result["counts"]["value_differs"] == 1 and result["calls"] == 2 and result["model"] == "stub",
          "run_crosscheck reports the difference, model and call count", str(result["counts"]))
    check(parser_rows[0]["value"] == "61", "the parser rows are left untouched")


def _stub_client(text, models=("gemini-2.5-flash",)):
    return SimpleNamespace(models=SimpleNamespace(
        generate_content=lambda **_kw: SimpleNamespace(text=text, candidates=[]),
        list=lambda: [SimpleNamespace(name=f"models/{m}") for m in models],
    ))


def check_short_calls() -> None:
    original = ai_crosscheck.make_client
    try:
        ai_crosscheck.make_client = lambda key=None: _stub_client(None)
        try:
            ai_crosscheck.suggest_aliases([{"parameter": "X", "value": "1", "unit": "%"}])
            ok = False
        except ai_crosscheck.AICheckError:
            ok = True
        check(ok, "an empty (blocked) Gemini reply raises AICheckError instead of crashing")

        ai_crosscheck.make_client = lambda key=None: _stub_client(
            '[{"extracted": "Kleifractie", "canonical": "Lutum (fractie < 2um)", "confidence": 0.9, "reason": "r"}]')
        suggestions = ai_crosscheck.suggest_aliases([{"parameter": "Kleifractie", "value": "1", "unit": "%"}])
        check(suggestions and suggestions[0]["canonical"] == "Lutum (fractie < 2um)",
              "alias suggestions are parsed", str(suggestions))

        ai_crosscheck.make_client = lambda key=None: None
        try:
            ai_crosscheck.summarise({}, [])
            ok = False
        except ai_crosscheck.AICheckError:
            ok = True
        check(ok, "no key gives a clear AICheckError")
    finally:
        ai_crosscheck.make_client = original


def check_health() -> None:
    original = llm_config.make_client
    saved = os.environ.get("CBC_LLM_MODEL_CHECK")
    try:
        llm_config.make_client = lambda key=None: None
        health = llm_config.health_check()
        check(not health["key_present"] and not health["reachable"] and health["error"],
              "health without a key says so")

        os.environ["CBC_LLM_MODEL_CHECK"] = "gemini-retired-model"
        llm_config.make_client = lambda key=None: _stub_client(
            "OK", models=("gemini-3.6-flash", "gemini-3.5-flash-lite"))
        health = llm_config.health_check()
        check(health["reachable"] and health["models_missing"] == ["gemini-retired-model"],
              "a configured model Google no longer lists is reported", str(health))
    finally:
        llm_config.make_client = original
        if saved is None:
            os.environ.pop("CBC_LLM_MODEL_CHECK", None)
        else:
            os.environ["CBC_LLM_MODEL_CHECK"] = saved


def main() -> int:
    print("Extraction is deterministic:")
    check_unknown_format_is_flagged_not_extracted()
    print("\nComparison:")
    check_compare()
    print("\nWhen to check:")
    check_reasons_and_fingerprint()
    print("\nCross-check:")
    check_run_crosscheck_uses_ai_only_for_advice()
    print("\nShort Gemini calls:")
    check_short_calls()
    print("\nHealth check:")
    check_health()
    print("\n" + ("PASS  AI only checks" if not failures else f"{failures} FAILURE(S)"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
