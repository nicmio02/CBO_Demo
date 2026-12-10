"""
Standalone verification for the AQUON multi-sample bundling fix.

Feeds synthetic AQUON page texts (pdftotext -layout style spacing) straight
into pipeline.parsers.parser_aquon.parse_aquon() and asserts that:
  - a single-sample report still yields exactly one sample_id (regression), and
  - a PDF bundling several distinct reports back to back is split correctly,
    with no parameter values blended across samples.

Run: .venv/bin/python -m pipeline.tests.test_aquon_multi_sample
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.parsers.parser_aquon import parse_aquon

FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        FAILURES.append(label)


def data_page(rapport_code: str, versie: str, pagina: str, van: str, monsterpuntcode: str,
              monsternummer: str, rows: list[str]) -> str:
    """Build a synthetic AQUON data page, matching the layout the real
    parser expects (header line + metadata + parameter rows)."""
    lines = [
        f"Rapportnummer: {rapport_code} / {versie} Pagina {pagina} van {van}",
        "Postbus 328",
        "4000 AH Tiel",
        "",
        f"Monsterpuntcode {monsterpuntcode}",
        f"Monsternummer {monsternummer}",
        "Matrix Bodem/Sediment",
        "",
        "Metalen                                                                      Eurofins Omegam",
        "Parameteromschrijving          Resultaat  Eenheid  Hoedanigheid              Normen  Opm",
    ]
    lines.extend(rows)
    return "\n".join(lines)


def test_single_sample_regression() -> None:
    """A single-report PDF must behave exactly as before: one sample_id."""
    print("\nTest A — single-sample AQUON report (regression)")
    pages = [
        data_page("R2309210165", "1", "2", "5", "19100540", "23-122141", [
            "chroom                                                48  mg/kg    t.o.v. drooggewicht        3",
            "lood                                                  87  mg/kg    t.o.v. drooggewicht        3",
            "zink                                                 230  mg/kg    t.o.v. drooggewicht        3",
        ]),
    ]
    df = parse_aquon(pages)
    sample_ids = set(df["sample_id"])
    check("exactly one sample_id extracted", len(sample_ids) == 1, f"got {sample_ids}")
    check("sample_id matches Monsternummer", sample_ids == {"23-122141"})
    lood = df[(df["sample_id"] == "23-122141") & (df["parameter"] == "lood")]["value"].tolist()
    check("lood value correct", lood == ["87"], f"got {lood}")


def test_bundled_multi_sample() -> None:
    """A PDF bundling several distinct AQUON reports must yield one
    sample_id per embedded report, with no value blending."""
    print("\nTest B — bundled multi-sample AQUON PDF (the actual bug)")
    pages = [
        # Report 1: Monsterpuntcode 19100540 / Monsternummer 23-122141
        data_page("R2309210165", "1", "2", "5", "19100540", "23-122141", [
            "chroom                                                48  mg/kg    t.o.v. drooggewicht        3",
            "lood                                                  87  mg/kg    t.o.v. drooggewicht        3",
            "zink                                                 230  mg/kg    t.o.v. drooggewicht        3",
        ]),
        data_page("R2309210165", "1", "3", "5", "19100540", "23-122141", [
            "arseen                                                31  mg/kg    t.o.v. drooggewicht        3",
        ]),
        # Report 2: Monsterpuntcode 19100600 / Monsternummer 23-122135 (different sample!)
        data_page("R2309210163", "1", "2", "5", "19100600", "23-122135", [
            "chroom                                                37  mg/kg    t.o.v. drooggewicht        3",
            "lood                                                 120  mg/kg    t.o.v. drooggewicht        3",
            "zink                                                 360  mg/kg    t.o.v. drooggewicht        3",
        ]),
        # Report 3: Monsterpuntcode 19100570 / Monsternummer 23-122140 (a third sample)
        data_page("R2309210167", "1", "2", "5", "19100570", "23-122140", [
            "chroom                                                19  mg/kg    t.o.v. drooggewicht        3",
            "lood                                                  44  mg/kg    t.o.v. drooggewicht        3",
        ]),
    ]
    df = parse_aquon(pages)
    sample_ids = set(df["sample_id"])
    check("three distinct sample_ids extracted", len(sample_ids) == 3, f"got {sample_ids}")
    check(
        "sample_ids match the three Monsternummer values",
        sample_ids == {"23-122141", "23-122135", "23-122140"},
        f"got {sample_ids}",
    )

    def val(sample_id: str, param: str) -> list[str]:
        return df[(df["sample_id"] == sample_id) & (df["parameter"] == param)]["value"].tolist()

    check("sample 1 lood not blended with sample 2/3", val("23-122141", "lood") == ["87"], val("23-122141", "lood"))
    check("sample 2 lood not blended with sample 1/3", val("23-122135", "lood") == ["120"], val("23-122135", "lood"))
    check("sample 3 lood not blended with sample 1/2", val("23-122140", "lood") == ["44"], val("23-122140", "lood"))
    check("sample 1's continuation page (arseen) stayed attached to sample 1",
          val("23-122141", "arseen") == ["31"], val("23-122141", "arseen"))
    check("sample 3 has no arseen row (never reported for it)",
          val("23-122140", "arseen") == [])
    check("total row count matches expected (9 data rows + 3 meta rows = 12)", len(df) == 12, f"got {len(df)}")


def main() -> None:
    test_single_sample_regression()
    test_bundled_multi_sample()

    print()
    if FAILURES:
        print(f"❌ {len(FAILURES)} check(s) failed: {FAILURES}")
        sys.exit(1)
    print("✅ All checks passed.")


if __name__ == "__main__":
    main()
