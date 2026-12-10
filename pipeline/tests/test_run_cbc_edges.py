"""Two edge cases in run_cbc's scoring .

1. A weighted criterion with no limits used to get Passed=-1 while its weight
   still counted in the denominator, so it dragged the score down without
   ever being able to pass. It now counts towards neither score nor coverage.
2. The loop meant to align the distance and spec-type matrices to the pass/fail
   matrix only rebound a local name, so a target whose criteria all lacked a
   value was missing from them.

Builds a throwaway two-target rules database; needs no Postgres or sample_data.

Run: .venv/bin/python -m pipeline.tests.test_run_cbc_edges
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402

from pipeline.cbc_rules import run_cbc  # noqa: E402

NO_MIN, NO_MAX = 0, 999999


def _rules_db(path: Path) -> None:
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE TARGET (TargetID INTEGER, Name TEXT);
        CREATE TABLE EIGENSCHAP (EigID INTEGER, Name TEXT);
        CREATE TABLE HEEFT (TargetID INTEGER, EigID INTEGER, Min REAL, Max REAL, Weight REAL);
    """)
    db.executemany("INSERT INTO TARGET VALUES (?, ?)", [(1, "Scored"), (2, "Unmeasured")])
    db.executemany("INSERT INTO EIGENSCHAP VALUES (?, ?)",
                   [(1, "Kalk (CaCO3)"), (2, "Gehalte organische stof"), (3, "CEC")])
    db.executemany("INSERT INTO HEEFT VALUES (?, ?, ?, ?, ?)", [
        (1, 1, NO_MIN, 1.5, 1.0),       # kalk <= 1.5: passes
        (1, 2, NO_MIN, NO_MAX, 1.0),    # OS without limits: must not count
        (2, 3, 100, NO_MAX, 1.0),       # CEC >= 100: the sample has no CEC
    ])
    db.commit()
    db.close()


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    sample = pd.DataFrame([{"SampleID": "S1", "DateProcessed": "2026-10-29",
                            "Kalk (CaCO3)": 1.0, "Gehalte organische stof": 7.0}])
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "rules.db"
        _rules_db(db_path)
        results, scoring, distance, absolute, spec, coverage = run_cbc(sample, str(db_path))

    check(results["Scored"] == 1.0,
          f"a criterion without limits does not lower the score (got {results['Scored']})")
    check(coverage["Scored"]["criteria_total"] == 1 and coverage["Scored"]["fraction"] == 1.0,
          f"nor count towards coverage ({coverage['Scored']})")
    check(scoring.at["Gehalte organische stof", "Scored"] == -1
          and spec.at["Gehalte organische stof", "Scored"] == "none",
          "it is still listed, as unscored with spec type 'none'")
    check(all(list(m.columns) == list(scoring.columns) and list(m.index) == list(scoring.index)
              for m in (distance, absolute, spec)),
          f"distance and spec matrices are aligned to the scoring matrix "
          f"(scoring {list(scoring.columns)}, distance {list(distance.columns)})")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
