"""SYNLAB/SGS reports print at most five sample columns per page.

A report with more samples continues on pages headed 006, 007, ...; the parser
used to take every sample ID in the document and drop each row whose value
count differed, so such reports gave no values. One PDF can also hold several
reports that each number their samples from 001.

Run: .venv/bin/python -m pipeline.tests.test_synlab_pages
"""
from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.parsers.parser_synlab import parse_synlab  # noqa: E402


def _page(report: str, ids: list[str], rows: list[tuple[str, str, list[str]]]) -> str:
    """Page text in the pdftotext -layout shape of a SYNLAB certificate page."""
    lines = [
        "                                        Blad 2 van 6",
        "                    Analyserapport",
        f"Rapportnummer      {report}   - 1          Rapportagedatum  11-06-2018",
        "",
        "Analyse                Eenheid Q   " + "   ".join(f"{i:>8}" for i in ids),
        "",
    ]
    for name, unit, values in rows:
        lines.append(f"{name:<30}{unit:<10}S   " + "   ".join(f"{v:>8}" for v in values))
    return "\n".join(lines)


def _parse(pages: list[str]):
    with contextlib.redirect_stdout(io.StringIO()):
        return parse_synlab(pages)


def _value(df, sample: str, parameter: str) -> str | None:
    hit = df[(df.sample_id == sample) & (df.parameter == parameter)]
    return hit.value.iloc[0] if len(hit) else None


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    seven = [
        _page("12799432", ["001", "002", "003", "004", "005"],
              [("droge stof", "gew.-%", ["51.7", "71.3", "71.0", "49.2", "50.7"]),
               ("koper", "mg/kgds", ["11", "12", "<5", "30", "36"])]),
        _page("12799432", ["006", "007"],
              [("droge stof", "gew.-%", ["62.2", "66.9"]),
               ("koper", "mg/kgds", ["19", "<5"])]),
    ]
    df = _parse(seven)
    check(sorted(df.sample_id.unique()) == ["001", "002", "003", "004", "005", "006", "007"],
          "seven samples over two page sets are all found")
    check(_value(df, "005", "droge stof") == "50.7", "a value on the first page set lands on its sample")
    check(_value(df, "006", "droge stof") == "62.2" and _value(df, "007", "koper") == "<5",
          "values on the continuation page land on 006 and 007")
    check(len(df) == 14, f"one row per sample and parameter ({len(df)})")

    two_reports = seven + [
        _page("12794669", ["001", "002"],
              [("droge stof", "gew.-%", ["34.1", "46.5"])]),
    ]
    df = _parse(two_reports)
    check(_value(df, "12794669-001", "droge stof") == "34.1"
          and _value(df, "12799432-001", "droge stof") == "51.7",
          "two reports in one PDF keep their own 001")
    check(df.sample_id.str.contains("-").all(), "with two reports every sample carries its report number")

    assessment = "Toetsing  BoToVa\ndroge stof   gew.-%   S   99.9\n"
    df = _parse([seven[0], assessment])
    check(_value(df, "001", "droge stof") == "51.7" and len(df) == 10,
          "a page without a sample column header is not read")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
