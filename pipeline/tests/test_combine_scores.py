"""A sample id shared by several documents must keep every real value.

Every document writes every REQUIRED_COLS parameter, NULL where it has no
value. combine_stored_scores used to let the latest write win outright, so a
BemestingsWijzer processed after its WBO erased the WBO's grain size under the
shared sample id. Per parameter the latest non-NULL value now wins.

Run: .venv/bin/python -m pipeline.tests.test_combine_scores
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.orchestration import combine_stored_scores  # noqa: E402

ROWS_OLDEST_FIRST = [
    # WBO, processed first
    {"parameter": "Lutumgehalte (% ds)", "value": 19.4},
    {"parameter": "Gehalte organische stof", "value": 7.1},
    {"parameter": "CEC", "value": None},
    {"parameter": "Korrelverdeling (M50)", "value": None},
    # BW, processed later
    {"parameter": "Lutumgehalte (% ds)", "value": None},
    {"parameter": "Gehalte organische stof", "value": 11.3},
    {"parameter": "CEC", "value": 229.0},
    {"parameter": "Korrelverdeling (M50)", "value": None},
]
EXPECTED = {
    "Lutumgehalte (% ds)": 19.4,        # a later NULL does not erase it
    "Gehalte organische stof": 11.3,    # a later real value still replaces an earlier one
    "CEC": 229.0,                       # a later value fills an earlier NULL
    "Korrelverdeling (M50)": None,      # NULL only when no document has a value
}


def main() -> int:
    got = combine_stored_scores(ROWS_OLDEST_FIRST)
    if got != EXPECTED:
        print(f"FAIL  combined scores {got}, expected {EXPECTED}")
        return 1
    print("PASS  the latest non-NULL value wins per parameter; NULL never erases a value")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
