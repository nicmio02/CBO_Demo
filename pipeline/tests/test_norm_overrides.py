"""What-if norms : a request may change a criterion's limits
for that request only. Only the overridden criterion of the named target may
change, the rules database must stay as it is, and unusable overrides are
refused with a message.

Runs against the committed data/CBO_rules.db; needs no Postgres or sample_data.

Run: .venv/bin/python -m pipeline.tests.test_norm_overrides
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from backend.app.services.norms import load_criteria_rules, validate_norm_overrides  # noqa: E402
from backend.app.models import NormOverrideIn  # noqa: E402
from pipeline.cbc_rules import run_cbc  # noqa: E402

RULES_DB = PROJECT_ROOT / "data" / "CBO_rules.db"
SILT, ZAND = "Silt (2um < fractie < 63um)", "Zand (63um < fractie < 2mm)"


def _refusal(items: list[NormOverrideIn], rules: list[dict]) -> str:
    try:
        validate_norm_overrides(items, rules)
    except HTTPException as exc:
        return f"{exc.status_code} {exc.detail}"
    return ""


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    db_hash = hashlib.sha256(RULES_DB.read_bytes()).hexdigest()
    # Silt 5 fails Betonzand's <= 3 % md; sand 70 passes its >= 60.
    sample = pd.DataFrame([{"SampleID": "S1", "DateProcessed": "2026-11-17", SILT: 5.0, ZAND: 70.0}])
    base, base_scoring, *_ = run_cbc(sample, str(RULES_DB))
    overrides = {("Betonzand", SILT): (None, 6.0)}
    changed, scoring, *_ = run_cbc(sample, str(RULES_DB), norm_overrides=overrides)

    check(base_scoring.at[SILT, "Betonzand"] == 0 and scoring.at[SILT, "Betonzand"] == 1,
          "raising Betonzand's silt maximum to 6 makes silt 5 pass")
    check(base["Betonzand"] == 0.5 and changed["Betonzand"] == 1.0,
          f"and the Betonzand score follows ({base['Betonzand']} -> {changed['Betonzand']})")
    check(scoring.at[SILT, "Asfaltzand"] == 0 and changed["Asfaltzand"] == base["Asfaltzand"],
          "Asfaltzand, with the same silt criterion, is unchanged")
    others = [name for name in base if name != "Betonzand" and base[name] != changed[name]]
    check(not others, f"no other target's score changes ({others})")
    check(hashlib.sha256(RULES_DB.read_bytes()).hexdigest() == db_hash, "the rules database is not modified")
    again, *_ = run_cbc(sample, str(RULES_DB))
    check(again == base, "a request without overrides scores the stored norms again")

    rules = load_criteria_rules(str(RULES_DB))
    ok = validate_norm_overrides([NormOverrideIn(target="Betonzand", parameter=SILT, max=6)], rules)
    check(ok == {("Betonzand", SILT): (None, 6.0)}, "a valid override is accepted")
    check("Onbekend criterium" in _refusal([NormOverrideIn(target="Betonzand", parameter="pH-waarde", max=6)], rules),
          "an override for a criterion the target does not have is refused")
    check("minstens een grens" in _refusal([NormOverrideIn(target="Betonzand", parameter=SILT)], rules),
          "an override without any limit is refused")
    check("groter dan" in _refusal([NormOverrideIn(target="Betonzand", parameter=SILT, min=5, max=2)], rules),
          "a minimum above the maximum is refused")
    check("0 of meer" in _refusal([NormOverrideIn(target="Betonzand", parameter=SILT, max=-1)], rules),
          "a negative limit is refused")
    two = [NormOverrideIn(target="Betonzand", parameter=SILT, max=6), NormOverrideIn(target="Betonzand", parameter=SILT, max=7)]
    check("twee keer" in _refusal(two, rules), "the same criterion twice is refused")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
