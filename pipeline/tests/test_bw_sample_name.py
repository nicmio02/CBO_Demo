"""Standalone Eurofins Agro reports name their sample after the parcel.

Codes like "SMM04" have digits, but farm parcels often do not ("Brunsveld
strat."); the old rule required a digit and so found no sample, or took the
address line "Postbus 170".

Run: .venv/bin/python -m pipeline.tests.test_bw_sample_name
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.parsers.parser_bemestingswijzer_standalone import _find_sample_name  # noqa: E402


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    parcel = [
        "Rapport\nTeelt\nPostbus 170\nNL - 6700 AD Wageningen\nachterstuk\nResultaat  Eenheid\n",
        "achterstuk\nResultaat     Essentiële nutriënten\n",
        "Rapport\nachterstuk\nMethode   Resultaat   Eenheid\n",
    ]
    name = _find_sample_name(parcel)
    check(name == "achterstuk", f"a parcel name without digits is found ({name!r})")

    code = [
        "Rapport\nBemestingsWijzer\nBinnenhaven 5\nNL - 6709 PD Wageningen\nSMM04\n",
        "SMM04\nResultaat    Eenheid\n",
        "Rapport\nSMM04\nMethode   Resultaat\n",
    ]
    check(_find_sample_name(code) == "SMM04", "a sample code is still found")

    single = ["Rapport\nBemestingsWijzer\nPostbus 170\nBC BW-23-S1\nResultaat\n"]
    check(_find_sample_name(single) == "BC BW-23-S1",
          "a one-page report falls back to the first name with a digit, not the address")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
