"""Checks for the grain-size warning in backend/app/services/grain_size.py.

    .venv/bin/python -m backend.tests.test_grain_size

No database: grain_size_status is a pure function of a sample's scores.
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.services.grain_size import GRAIN_SIZE_PARAMETERS, grain_size_status  # noqa: E402
from pipeline.FeatureList import REQUIRED_COLS  # noqa: E402


def _check(label: str, ok: bool) -> int:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return int(not ok)


def main() -> int:
    total = 0
    md = {"Lutum (fractie < 2um)": 24.9, "Silt (2um < fractie < 63um)": 59.0, "Zand (63um < fractie < 2mm)": 16.1}
    ds = {"Lutumgehalte (% ds)": 19.4, "Siltgehalte (% ds)": 54.83, "Zandgehalte (% ds)": 12.38}

    total += _check("every parameter it looks for is a canonical",
                    all(name in REQUIRED_COLS for name in GRAIN_SIZE_PARAMETERS))
    total += _check("lutum, silt and sand on MD basis is complete",
                    grain_size_status(md) == {"complete": True, "found": ["lutum", "silt", "zand"]})
    total += _check("DS-basis canonicals count too",
                    grain_size_status(ds)["complete"])
    total += _check("a mix of bases counts",
                    grain_size_status({"Lutumgehalte (% ds)": 19.4, "Silt (2um < fractie < 63um)": 59.0,
                                       "Zandgehalte (% ds)": 12.38})["complete"])
    lutum_only = grain_size_status({"Lutumgehalte (% ds)": 12.6, "Gehalte organische stof": 5.0})
    total += _check("lutum alone is incomplete, and says what was found",
                    lutum_only == {"complete": False, "found": ["lutum"]})
    total += _check("NULL, NaN and run_cbc's -1 do not count as a value",
                    grain_size_status({"Lutum (fractie < 2um)": None, "Silt (2um < fractie < 63um)": float("nan"),
                                       "Zand (63um < fractie < 2mm)": -1})
                    == {"complete": False, "found": []})
    total += _check("a sample with no values at all is incomplete",
                    grain_size_status({}) == {"complete": False, "found": []})

    print("\n" + ("PASS  the grain-size check holds" if not total else f"{total} FAILURE(S)"))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
