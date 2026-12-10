"""A lab's own measurement of a fraction the matcher can only approximate wins
over the approximation .

The matcher estimates "Leemfractie (< 10 µm)" from the < 16 µm point and
"(20 < fractie < 63um)" from 16-63 µm (RANGE_FRACTION_NOTES). It used to let
those estimates replace a value the report measured itself; now the
measurement is kept and the estimate is used only when the report has no
measurement. (The range-bin route has the same guard, but no alias produces
range bins today, so it cannot be fed from a report here.)

Needs no Postgres or sample_data.

Run: .venv/bin/python -m pipeline.tests.test_measured_proxy_fractions
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.matcher import match_parameters  # noqa: E402

LEEM10 = "Leemfractie (fractie < 10um)"
BASE = [
    {"parameter": "organische stof", "value": "5", "unit": "%"},
    {"parameter": "kalk", "value": "3", "unit": "%"},
]
SERIES = [
    {"parameter": f"korrelgroottefractie < {size} um / minerale delen", "value": str(value), "unit": "%"}
    for size, value in ((2, 10), (16, 20), (63, 35), (250, 70), (2000, 100))
]
MEASURED = {"parameter": "leemfractie", "value": "15", "unit": "% MD"}


def _leem10(rows: list[dict]) -> float:
    logging.disable(logging.CRITICAL)
    try:
        scoring = match_parameters([dict(row, sample_id="S") for row in rows])
    finally:
        logging.disable(logging.NOTSET)
    return float(scoring[LEEM10].iloc[0])


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    check(_leem10(BASE + SERIES) == 20, "without a measurement, < 10 µm is estimated from the < 16 µm point")
    check(_leem10(BASE + SERIES + [MEASURED]) == 15, "a measured < 10 µm beside a cumulative series is kept")
    check(_leem10(BASE + [MEASURED]) == 15, "a measured < 10 µm without any series is kept as before")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
