"""Checks for the smaller correctness fixes.

    .venv/bin/python -m pipeline.tests.test_small_fixes
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline import matcher  # noqa: E402
from pipeline.sample_merger import DocumentSample, _extract_key  # noqa: E402


def _sample(sample_id: str, fmt: str = "bemestingswijzer") -> DocumentSample:
    return DocumentSample(
        document_id="d1", sample_id=sample_id, source_format=fmt,
        role="supplement", rows=[],
    )


def check_case_b_zero_padding() -> int:
    """Cases A, C and D strip leading zeros from the point; B must too."""
    pairs = [
        ("BW-023-S1", "BW-23-S1"),
        ("BC BW_007-S2", "BW-7-S2"),
        ("BW-23-S1", "BW_23-S1"),
    ]
    failures = 0
    for left, right in pairs:
        a = _extract_key(_sample(left), "B")
        b = _extract_key(_sample(right), "B")
        ok = a is not None and a == b
        print(f"  {'PASS' if ok else 'FAIL'}  {left:16} == {right:12} -> {a} vs {b}")
        failures += not ok

    # A genuinely different point must still not match.
    a = _extract_key(_sample("BW-23-S1"), "B")
    b = _extract_key(_sample("BW-24-S1"), "B")
    ok = a != b
    print(f"  {'PASS' if ok else 'FAIL'}  BW-23-S1 != BW-24-S1")
    failures += not ok

    # A different layer must still not match.
    a = _extract_key(_sample("BW-23-S1"), "B")
    b = _extract_key(_sample("BW-23-S2"), "B")
    ok = a != b
    print(f"  {'PASS' if ok else 'FAIL'}  BW-23-S1 != BW-23-S2")
    return failures + (not ok)


def check_unknown_name_is_no_match() -> int:
    """A name the alias table doesn't know is reported as no_match, without any
    AI call, and never matched or scored (AI only checks; see ai_crosscheck)."""
    rows = [
        {"sample_id": "S1", "parameter": "Droge stof", "value": "20", "unit": "%"},
        {"sample_id": "S1", "parameter": "Volstrekt Onbekende Parameter", "value": "1", "unit": "%"},
    ]
    failures = 0
    ok = not any(hasattr(matcher, name) for name in ("_call_gemini", "resolve_parameter_matches", "genai"))
    print(f"  {'PASS' if ok else 'FAIL'}  the matcher has no Gemini code")
    failures += not ok

    # With diagnostic=True the diagnostic frame comes first.
    diag, scoring = matcher.match_parameters(rows, min_confidence=0.7, diagnostic=True)
    unknown = diag[diag["extracted_parameter"] == "Volstrekt Onbekende Parameter"]
    ok = list(unknown["status"]) == ["no_match"] and list(unknown["conversion_source"]) == ["none"]
    if not ok:
        print(f"  rows seen: {unknown.to_dict('records')}")
    print(f"  {'PASS' if ok else 'FAIL'}  an unknown name leaves one no_match row")
    failures += not ok

    ok = "ai" not in set(diag["conversion_source"])
    print(f"  {'PASS' if ok else 'FAIL'}  no value is matched by AI")
    failures += not ok

    # The alias-resolved parameter must still have been processed.
    alias_ok = any(
        r == "Droge stof" for r in diag.get("canonical_parameter", [])
    )
    print(f"  {'PASS' if alias_ok else 'FAIL'}  alias-resolved parameters unaffected")
    return failures + (not alias_ok)


def main() -> int:
    total = 0
    print("Case B zero padding (C5):")
    total += check_case_b_zero_padding()
    print("\nUnknown names are no_match, never AI-matched:")
    total += check_unknown_name_is_no_match()
    print("\n" + ("PASS  all small fixes hold" if not total else f"{total} FAILURE(S)"))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
