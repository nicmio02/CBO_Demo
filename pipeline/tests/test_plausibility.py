"""Plausibility checks flag impossible values and leave clean samples alone.

Values are taken from real samples in the 2026-10-31 evaluation:
- Amsterdam MV89: the lab printed Gloeirest 110 %, so Gloeiverlies is -10 %.
- ALE4 7935842: the lab printed "< 16 um" above "< 63 um".
- Port of NorthHarbor MV23: 63-250 um (ds) above all sand (ds).
- NorthHarbor MV15 (merged): gravimetric lutum next to laser silt and sand sums to
  113 %; the lab's laser clay is 7.3 %.
- NorthHarbor 8724703 (Omegam WBO): clean.

Run: .venv/bin/python -m pipeline.tests.test_plausibility
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.FeatureList import REQUIRED_COLS  # noqa: E402
from pipeline.plausibility import ORDER_RULES, PERCENT_PARAMETERS, check_plausibility  # noqa: E402

MV89 = {"Gloeiverlies": -10.0, "Gehalte organische stof": 3.4, "Kalk (CaCO3)": 15.0,
        "Zandgehalte (% ds)": 44.227, "Lutumgehalte (% ds)": 17.5}
ALE4_7935842 = {"Minerale Delen < 2um": 21.16, "Minerale Delen < 16um": 61.73,
                "Minerale Delen < 63um": 22.78, "Minerale Delen < 250um": 68.87}
PORT_MV23 = {"Zandgehalte (% ds)": 2.0, "Fractie 63-250um (% ds)": 2.7429, "Fractie 250um-2mm (% ds)": 0.0}
LEIDEN_MV15 = {
    "Zand (63um < fractie < 2mm)": 51.3, "(250um < fractie < 2mm)": 16.4, "(63um < fractie < 250um)": 34.9,
    "Silt (2um < fractie < 63um)": 41.4, "(20 < fractie < 63um)": 21.2, "Lutum (fractie < 2um)": 20.53,
    "Gehalte organische stof": 11.45, "Kalk (CaCO3)": 6.4, "pH-waarde": 7.5, "Gloeiverlies": 11.0,
    "Minerale Delen < 2um": 7.3, "Minerale Delen < 16um": 27.5, "Minerale Delen < 63um": 48.7,
    "Minerale Delen < 250um": 83.6, "Zandgehalte (% ds)": 41.71, "Fractie 63-250um (% ds)": 28.37,
    "Fractie 250um-2mm (% ds)": 13.33, "CEC bezetting totaal": 100.0, "Stikstof levering": 185.0,
}
ROTTERDAM_8724703 = {
    "Zand (63um < fractie < 2mm)": 92.9, "(250um < fractie < 2mm)": 32.0, "(63um < fractie < 250um)": 60.9,
    "Silt (2um < fractie < 63um)": 4.5, "(20 < fractie < 63um)": 1.9, "Lutum (fractie < 2um)": 2.6,
    "Gehalte organische stof": 15.4, "Kalk (CaCO3)": 4.4, "Minerale Delen < 2um": 2.6,
    "Minerale Delen < 16um": 5.2, "Minerale Delen < 63um": 7.1, "Minerale Delen < 250um": 68.0,
    "Zandgehalte (% ds)": 74.41, "Fractie 63-250um (% ds)": 48.78, "Fractie 250um-2mm (% ds)": 25.63,
}


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    names = set(PERCENT_PARAMETERS) | {name for rule in ORDER_RULES for name in rule}
    check(names <= set(REQUIRED_COLS), "every checked parameter is a canonical")

    w = check_plausibility(MV89)
    check([(x["parameter"], x["rule"], x["limit"]) for x in w] == [("Gloeiverlies", "below_min", 0.0)],
          f"a negative Gloeiverlies is flagged ({w})")

    w = check_plausibility(ALE4_7935842)
    check([(x["parameter"], x["related"]) for x in w] == [("Minerale Delen < 16um", "Minerale Delen < 63um")],
          f"a finer fraction above a coarser one is flagged ({w})")

    w = check_plausibility(PORT_MV23)
    check([(x["parameter"], x["related"]) for x in w] == [("Fractie 63-250um (% ds)", "Zandgehalte (% ds)")],
          f"a sub-fraction above its total is flagged ({w})")

    w = check_plausibility(LEIDEN_MV15)
    check([(x["rule"], x["value"], x["related"], x["related_value"]) for x in w]
          == [("sum_exceeds", 113.2, "Minerale Delen < 2um", 7.3)],
          f"lutum + silt + zand above 105 % is reported with the lab's own clay value ({w})")
    check(check_plausibility(ROTTERDAM_8724703) == [], "a clean sample has no warnings")
    check(check_plausibility({"Lutum (fractie < 2um)": 100.05, "Gloeiverlies": -0.05}) == [],
          "rounding within 0.1 point is not flagged")
    check(check_plausibility({"pH-waarde": 15.2})[0]["rule"] == "above_max", "pH above 14 is flagged")
    check(check_plausibility({"Gloeiverlies": None, "Kalk (CaCO3)": -1, "CEC": float("nan")}) == [],
          "missing values (None, -1, NaN) are ignored")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
