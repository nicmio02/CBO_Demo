"""The merge rules must be applied identically when a merge is proposed and
when it is approved.

propose_project_merges() builds the merged row list with
sample_merger.merge_sample_params(). approve_project_merges() then rebuilds it
from extracted_parameters before scoring. If the two disagree, the values that
get scored are not the values the merger decided on.

Run: .venv/bin/python -m pipeline.tests.test_merge_rules
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.services.merger_service import rebuild_merged_rows  # noqa: E402
from pipeline.sample_merger import merge_sample_params  # noqa: E402

# A WBO reporting grain size under Analytico names, and a BemestingsWijzer
# reporting the same physical property under its own names. Rule 1.3 says the
# BW grain-size rows are dropped entirely when the WBO already has grain size,
# because two methods competing for one canonical confuse the matcher.
WBO_ROWS = [
    {"parameter": "Korrelgrootte < 2 µm, gravimetrisch", "value": "15.6", "unit": "% (m/m) ds"},
    {"parameter": "Organische stof", "value": "11.0", "unit": "% (m/m) ds"},
    {"parameter": "Koper", "value": "45", "unit": "mg/kg ds"},
]
SUPPLEMENT_ROWS = [
    {"parameter": "Klei (<2 µm)", "value": "22.0", "unit": "%"},          # grain size, different name
    {"parameter": "Slib (<16 µm)", "value": "38.0", "unit": "%"},         # grain size, different name
    {"parameter": "Organische stof", "value": "10.4", "unit": "%"},            # overlap -> __bw__ alias
    {"parameter": "Fosfor bodemvoorraad (PAL)", "value": "31", "unit": "mg/kg"},  # gap fill
    {"parameter": "Klei-humus (CEC)", "value": "229", "unit": "mmol+/kg"},    # not grain size despite "Klei"
]
# Supplement rows that are not grain size and must reach the matcher.
MUST_SURVIVE = {"Klei-humus (CEC)", "Fosfor bodemvoorraad (PAL)"}


def _scored(rows: list[dict]) -> set[str]:
    """Parameter names that reach the matcher (display-only aliases excluded)."""
    return {r["parameter"] for r in rows if not r["parameter"].startswith("__")}


def legacy_approval_rebuild(wbo_rows: list[dict], supp_rows: list[dict]) -> list[dict]:
    """What approve_project_merges used to do: a plain name-based gap fill.

    Kept so the regression this test guards stays visible.
    """
    merged = [dict(r) for r in wbo_rows if not r["parameter"].startswith("__")]
    seen = {r["parameter"].lower() for r in merged}
    for r in supp_rows:
        if r["parameter"].startswith("__"):
            continue
        if r["parameter"].lower() not in seen:
            merged.append(dict(r))
    return merged


def main() -> int:
    merged, _overlaps = merge_sample_params(WBO_ROWS, SUPPLEMENT_ROWS, "bemestingswijzer")
    proposed = _scored(merged)
    approved = _scored(rebuild_merged_rows(WBO_ROWS, SUPPLEMENT_ROWS, "bemestingswijzer"))

    print("scored by the merger  :", sorted(proposed))
    print("scored on approval    :", sorted(approved))

    only_on_approval = approved - proposed
    only_when_proposed = proposed - approved

    failures = 0
    if only_on_approval:
        print(f"\nFAIL  {len(only_on_approval)} row(s) scored on approval that the merger excluded:")
        for p in sorted(only_on_approval):
            print(f"        {p}")
        failures += 1
    if only_when_proposed:
        print(f"\nFAIL  {len(only_when_proposed)} row(s) the merger kept but approval drops:")
        for p in sorted(only_when_proposed):
            print(f"        {p}")
        failures += 1

    if failures:
        print("\nThe values scored are not the values the merger decided on.")
        return 1
    print("\nPASS  both paths score the same rows")

    dropped = sorted(MUST_SURVIVE - proposed)
    if dropped:
        print(f"FAIL  non-grain-size supplement rows dropped by the merge: {', '.join(dropped)}")
        return 1
    print(f"PASS  non-grain-size supplement rows survive ({', '.join(sorted(MUST_SURVIVE))})")

    # Organische stof reported by both labs is scored as their mean (CBC).
    scored_os = [r["value"] for r in rebuild_merged_rows(WBO_ROWS, SUPPLEMENT_ROWS, "bemestingswijzer")
                 if r["parameter"] == "Organische stof"]
    if scored_os != ["10.7"]:
        print(f"FAIL  organische stof from both labs should score their mean 10.7, got {scored_os}")
        return 1
    print("PASS  organische stof from both labs scores their mean (11.0, 10.4 -> 10.7)")

    # Guard the regression: the old rule must still be demonstrably wrong, or
    # this test would pass for the wrong reason.
    legacy = _scored(legacy_approval_rebuild(WBO_ROWS, SUPPLEMENT_ROWS))
    leaked = sorted(legacy - proposed)
    if not leaked:
        print("FAIL  the fixture no longer exercises the bug; strengthen it")
        return 1
    print(f"PASS  fixture still exercises the bug (old rule leaked: {', '.join(leaked)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
