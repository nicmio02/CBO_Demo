"""The committed rules database must be exactly what data/rules/*.csv describe.

scripts/build_rules_db.py validates the CSVs against the pipeline (every
parameter is in REQUIRED_COLS with the matcher's unit and is something the
matcher produces; every criterion CBO_rules.db scored is kept or removed with a
reason) and rebuilds the database. This test runs that validation and fails
when data/CBO_rules.db was edited by hand or not rebuilt after a CSV change.

Run: .venv/bin/python -m pipeline.tests.test_rules_db
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.build_rules_db import DB_PATH, RulesError, check  # noqa: E402


def main() -> int:
    if not DB_PATH.exists():
        print(f"FAIL  {DB_PATH} does not exist; run scripts/build_rules_db.py")
        return 1
    try:
        problems = check()
    except RulesError as e:
        print(f"FAIL  data/rules/*.csv do not validate:\n{e}")
        return 1
    if problems:
        for p in problems:
            print(f"FAIL  {p}; run scripts/build_rules_db.py")
        return 1
    print("PASS  data/rules/*.csv validate and data/CBO_rules.db matches them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
