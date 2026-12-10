"""The Excel template for hand-entered sample values (pipeline/manual_input.py).

Checks the write/read round trip, that every template field reaches its
canonical through the real matcher in the target unit, that every scorable
canonical in data/rules/parameters.csv can be reached from the template, and
that malformed workbooks fail with a message naming the problem.

Needs openpyxl; no Postgres or sample_data.

Run: .venv/bin/python -m pipeline.tests.test_manual_input
"""
from __future__ import annotations

import csv
import io
import logging
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from openpyxl import load_workbook  # noqa: E402

from pipeline.manual_input import (  # noqa: E402
    FIELDS,
    SHEET_NAME,
    TemplateError,
    read_template,
    write_template,
)
from pipeline.matcher import match_parameters  # noqa: E402

# One plausible value per field; grain fractions sum to 100.
SAMPLE = {
    "lutum": 10, "silt": 25, "zand": 65, "zand_63_250": 35, "zand_250_2000": 30,
    "fractie_16": 20, "leemfractie_10": 15, "d60_d10": 4.5, "m50": 120,
    "organische_stof": 5, "gloeiverlies": 6, "toc": 2.5, "kalk": 3, "grof": 1,
    "ph": 7.1, "fosfor_voorraad": 30, "fosfor_beschikbaar": 2.1, "stikstof_totaal": 1500,
    "ammonium": 10, "stikstof_levering": 90, "cn": 12, "zwavel_totaal": 0.05,
    "zwavel_beschikbaar": 20, "kalium_voorraad": 15, "magnesium_voorraad": 120,
    "calcium_beschikbaar": 4, "natrium_beschikbaar": 30, "zink_beschikbaar": 900,
    "koper_beschikbaar": 120, "cec": 150, "cec_totaal": 95, "cec_calcium": 80,
    "cec_kalium": 3, "cec_magnesium": 8,
}
# The lab-report notations: both cumulative series and a measured lutum. The
# mineral-parts series excludes the simple fractions, so it is a second sample.
SERIES_SAMPLE = {
    **{f"cum_md_{size}": value for size, value in
       ((2, 10), (8, 15), (16, 20), (32, 27), (50, 32), (63, 35), (125, 50), (250, 70), (500, 85), (1000, 95), (2000, 100))},
    **{f"cum_ds_{size}": value for size, value in
       ((2, 9), (8, 13), (16, 18), (32, 24), (50, 29), (63, 32), (125, 45), (250, 64), (500, 77), (1000, 86), (2000, 91))},
    "lutum_gemeten": 12, "organische_stof": 5, "kalk": 3, "grof": 1,
}


def _scored(df):
    logging.disable(logging.CRITICAL)
    try:
        rows = df.to_dict(orient="records")
        return match_parameters(rows, diagnostic=True)
    finally:
        logging.disable(logging.NOTSET)


def _rewrite(content: bytes, edits: dict[str, object]) -> bytes:
    wb = load_workbook(io.BytesIO(content))
    for ref, value in edits.items():
        wb[SHEET_NAME][ref] = value
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _cell(content: bytes, key: str, column: str = "D") -> str:
    ws = load_workbook(io.BytesIO(content))[SHEET_NAME]
    row = next(r for r in range(1, ws.max_row + 1) if ws[f"C{r}"].value == key)
    return f"{column}{row}"


def _error(content: bytes) -> str:
    try:
        read_template(content)
    except TemplateError as exc:
        return str(exc)
    return ""


def _with_padding(content: bytes, size: int) -> bytes:
    """The workbook with an extra member of `size` zero bytes, which compresses to almost nothing."""
    buffer = io.BytesIO(content)
    with zipfile.ZipFile(buffer, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/padding.bin", b"\0" * size)
    return buffer.getvalue()


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    check(set(SAMPLE) | set(SERIES_SAMPLE) == {field.key for field in FIELDS},
          "the two test samples fill every template field")

    filled = write_template({"MV01": SAMPLE, "MV02": {"lutum": "8,5", "organische_stof": "<0,5"}})
    df = read_template(filled)
    check(sorted(df["sample_id"].unique()) == ["MV01", "MV02"], "both samples are read back")
    check(set(df["source_format"]) == {"template"}, "rows carry source_format 'template'")
    mv02 = dict(zip(df[df.sample_id == "MV02"].parameter, df[df.sample_id == "MV02"].value))
    check(mv02.get("organische stof") == "<0,5", f"'<0,5' is kept for the matcher ({mv02})")
    check(mv02.get("korrelgroottefractie < 2 um / minerale delen") == "8.5",
          "a decimal comma in a grain fraction is read as a number")

    diagnostic, scoring = _scored(df[df.sample_id == "MV01"])
    bad = diagnostic[diagnostic["status"].isin(["no_match", "unit_not_in_registry"])
                     | diagnostic["status"].astype(str).str.startswith("low_confidence")]
    check(bad.empty, f"every template row is matched ({bad[['extracted_parameter', 'status']].values.tolist()})")
    expected = {
        "Lutum (fractie < 2um)": 10, "Silt (2um < fractie < 63um)": 25, "Zand (63um < fractie < 2mm)": 65,
        "(63um < fractie < 250um)": 35, "(250um < fractie < 2mm)": 30, "Minerale Delen < 16um": 20,
        "Leemfractie (fractie < 10um)": 15, "Gehalte organische stof": 5, "pH-waarde": 7.1,
        "Zink beschikbaar": 900, "CEC bezetting magnesium": 8, "Zwavel totaal": 0.05,
    }
    wrong = {c: scoring[c].iloc[0] for c, v in expected.items() if abs(float(scoring[c].iloc[0]) - v) > 1e-6}
    check(not wrong, f"values arrive unchanged in the target unit (wrong: {wrong})")

    canonicals = {row["canonical"] for row in csv.DictReader(open(PROJECT_ROOT / "data/rules/parameters.csv"))}
    unreached = sorted(c for c in canonicals if c in scoring.columns and float(scoring[c].iloc[0]) == -1)
    missing = sorted(c for c in canonicals if c not in scoring.columns)
    check(not unreached and not missing,
          f"every scorable canonical is reachable from the template (unreached {unreached}, missing {missing})")

    series_df = read_template(write_template({"MV05": SERIES_SAMPLE}))
    series_diag, series_scoring = _scored(series_df)
    bad = series_diag[series_diag["status"].isin(["no_match", "unit_not_in_registry"])
                      | series_diag["status"].astype(str).str.startswith("low_confidence")]
    check(bad.empty, f"every lab-notation row is matched ({bad[['extracted_parameter', 'status']].values.tolist()})")
    got = {c: float(series_scoring[c].iloc[0]) for c in
           ("Silt (2um < fractie < 63um)", "Zand (63um < fractie < 2mm)", "Lutumgehalte (% ds)", "(63um < fractie < 250um)")}
    check(got["Silt (2um < fractie < 63um)"] == 25 and got["Zand (63um < fractie < 2mm)"] == 65
          and got["(63um < fractie < 250um)"] == 35,
          f"silt and sand come from the mineral-parts series ({got})")
    check(got["Lutumgehalte (% ds)"] == 12, f"the measured lutum is kept over the series ({got['Lutumgehalte (% ds)']})")

    ds_only = {f"cum_ds_{size}": SERIES_SAMPLE[f"cum_ds_{size}"] for size in (2, 16, 63, 250, 2000)}
    _, ds_scoring = _scored(read_template(write_template({"MV06": {**ds_only, "organische_stof": 5, "kalk": 3}})))
    check(round(float(ds_scoring["Lutum (fractie < 2um)"].iloc[0]), 2) == round(9 / 0.91, 2),
          "a dry-solids series alone is put on the mineral basis like a lab report")

    split_only = write_template({"S": {"lutum": 10, "silt": 25, "zand_63_250": 35, "zand_250_2000": 30}})
    _, split_scoring = _scored(read_template(split_only))
    check(float(split_scoring["Zand (63um < fractie < 2mm)"].iloc[0]) == 65,
          "sand is the sum of its split when only the split is given")

    blank = write_template()
    check("geen monsters" in _error(blank), "an empty template is refused")
    check("geen monsternaam" in _error(_rewrite(blank, {_cell(blank, "ph", "E"): 7})),
          "values without a sample name are refused")
    named = _rewrite(blank, {"D1": "A", "E1": "A", _cell(blank, "ph"): 7, _cell(blank, "ph", "E"): 7})
    check("meer dan één kolom" in _error(named), "a duplicate sample name is refused")
    check("geen getal" in _error(_rewrite(blank, {"D1": "A", _cell(blank, "ph"): "zeven"})),
          "text that is not a number is refused, naming the cell")
    check("lutum + silt" in _error(_rewrite(blank, {"D1": "A", _cell(blank, "silt"): 20})),
          "silt without lutum is refused")
    both = write_template({"A": {"lutum": 10, "cum_md_63": 35}})
    check("niet allebei" in _error(both), "simple fractions and the mineral-parts series together are refused")
    falling = write_template({"A": {"cum_ds_63": 40, "cum_ds_250": 30}})
    check("loopt op" in _error(falling), "a cumulative series that goes down is refused")
    mismatch = write_template({"A": {"lutum": 10, "silt": 25, "zand": 65, "zand_63_250": 10, "zand_250_2000": 10}})
    check("wijkt af van zand" in _error(mismatch), "a sand split that does not add up is refused")
    check("geen (actuele) template" in _error(_rewrite(blank, {"C1": "x"})), "a foreign workbook is refused")
    check("leesbaar" in _error(b"not an excel file"), "a non-Excel file is refused")
    check("pakt uit tot" in _error(_with_padding(blank, 60 * 1024 * 1024)),
          "a workbook that unpacks to more than 50 MB is refused before it is opened")
    check("pakt uit tot" not in _error(_with_padding(blank, 1024 * 1024)),
          "a little extra content inside the workbook is still read")
    try:
        write_template({"A": {"bestaat_niet": 1}})
        check(False, "an unknown field key is refused when writing")
    except TemplateError:
        check(True, "an unknown field key is refused when writing")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
