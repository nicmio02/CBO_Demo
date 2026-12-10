"""Sample values entered by hand: the Excel template, and reading it back.

A filled-in template (or the manual-entry form, which the backend turns into
the same workbook) becomes rows of the shape the PDF parser produces
(sample_id, parameter, value, unit, source_format), so matching, corrections
and scoring are exactly those of an uploaded lab report.

Grain size can be entered the way the lab reports print it: a cumulative
series on the mineral parts or on the dry solids, a separately measured lutum,
or simply as lutum, silt and sand. The simple fractions are converted here into
the mineral-parts series, because the matcher derives every grain-size
canonical from a series and recognises no direct silt or sand row; the other
notations go to the matcher under the names the lab reports use.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
import zipfile

import pandas as pd

SOURCE_FORMAT = "template"
SHEET_NAME = "Monsters"
HELP_SHEET_NAME = "Uitleg"
# Header of the hidden key column; identifies the template and its layout.
KEY_HEADER = "sleutel:v1"
FIRST_SAMPLE_COLUMN = 4
SAMPLE_COLUMNS = 30
GRAIN_SUM_TOLERANCE = 0.5


@dataclass(frozen=True)
class TemplateField:
    key: str
    label: str
    unit_label: str
    group: str
    # Name and unit handed to the matcher (an ALIAS_MAP key); None for the
    # grain fractions, which become the cumulative series instead.
    alias: str | None = None
    unit: str | None = None


GRAIN_GROUP = "Korrelverdeling: lutum, silt en zand (% van de minerale delen < 2 mm)"
CUM_MD_GROUP = "Korrelverdeling: cumulatief, % van de minerale delen kleiner dan"
CUM_DS_GROUP = "Korrelverdeling: cumulatief, % van de droge stof kleiner dan"
OTHER_GRAIN_GROUP = "Korrelverdeling: overig"
# The two series are the lab-report notations; the entry form folds them away.
ADVANCED_GROUPS = frozenset({CUM_MD_GROUP, CUM_DS_GROUP})
SIEVE_SIZES_UM = (2, 8, 16, 32, 50, 63, 125, 250, 500, 1000, 2000)


def _sieve_label(size_um: int) -> str:
    return "< 2 mm" if size_um == 2000 else f"< {size_um} µm"


FIELDS: tuple[TemplateField, ...] = (
    TemplateField("lutum", "Lutum (< 2 µm)", "%", GRAIN_GROUP),
    TemplateField("silt", "Silt (2–63 µm)", "%", GRAIN_GROUP),
    TemplateField("zand", "Zand (63 µm–2 mm)", "%", GRAIN_GROUP),
    TemplateField("zand_63_250", "  waarvan 63–250 µm", "%", GRAIN_GROUP),
    TemplateField("zand_250_2000", "  waarvan 250 µm–2 mm", "%", GRAIN_GROUP),

    *(
        TemplateField(f"cum_md_{size}", _sieve_label(size), "% md", CUM_MD_GROUP,
                      f"korrelgroottefractie < {size} um / minerale delen", "%")
        for size in SIEVE_SIZES_UM
    ),
    *(
        TemplateField(f"cum_ds_{size}", _sieve_label(size), "% ds", CUM_DS_GROUP,
                      f"korrelgroottefractie < {size} um", "%")
        for size in SIEVE_SIZES_UM
    ),

    # "pipet" in the name marks it as a NEN-method measurement, which the
    # matcher keeps over a lutum derived from a series.
    TemplateField("lutum_gemeten", "Lutum gemeten (pipet of gravimetrisch)", "% ds", OTHER_GRAIN_GROUP,
                  "lutumgehalte (pipetmethode)", "% (m/m ds)"),
    TemplateField("fractie_16", "Slib (< 16 µm)", "% md", OTHER_GRAIN_GROUP, "minerale delen < 16um", "% MD"),
    TemplateField("leemfractie_10", "Leemfractie < 10 µm", "% md", OTHER_GRAIN_GROUP, "leemfractie", "% MD"),
    TemplateField("d60_d10", "Homogeniteit (D60/D10)", "-", OTHER_GRAIN_GROUP, "d60/d10", "-"),
    TemplateField("m50", "M50", "µm", OTHER_GRAIN_GROUP, "m50", "um"),

    TemplateField("organische_stof", "Organische stof", "% ds", "Organische stof, kalk en grof materiaal", "organische stof", "%"),
    TemplateField("gloeiverlies", "Gloeiverlies", "% ds", "Organische stof, kalk en grof materiaal", "gloeiverlies", "%"),
    TemplateField("toc", "Organische koolstof (TOC)", "% ds", "Organische stof, kalk en grof materiaal", "toc", "%"),
    TemplateField("kalk", "Kalk (CaCO3)", "% ds", "Organische stof, kalk en grof materiaal", "kalk", "%"),
    TemplateField("grof", "Grof materiaal > 2 mm", "% ds", "Organische stof, kalk en grof materiaal", "grof materiaal", "%"),

    TemplateField("ph", "pH (CaCl2)", "-", "Zuurgraad en nutriënten", "ph", "pH"),
    TemplateField("fosfor_voorraad", "Fosfor voorraad (P-AL)", "mg P2O5/kg", "Zuurgraad en nutriënten", "fosfor voorraad", "mg P2O5/kg"),
    TemplateField("fosfor_beschikbaar", "Fosfor beschikbaar", "mg P/kg", "Zuurgraad en nutriënten", "fosfor beschikbaar", "mg P/kg"),
    TemplateField("stikstof_totaal", "Stikstof totaal", "mg N/kg", "Zuurgraad en nutriënten", "stikstof totaal", "mg N/kg"),
    TemplateField("ammonium", "Ammonium", "mg NH4+/kg", "Zuurgraad en nutriënten", "ammonium totaal", "mg NH4+/kg"),
    TemplateField("stikstof_levering", "Stikstof levering", "kg N/ha", "Zuurgraad en nutriënten", "stikstof levering", "kg N/ha"),
    TemplateField("cn", "C/N-verhouding", "-", "Zuurgraad en nutriënten", "c/n verhouding", "-"),
    TemplateField("zwavel_totaal", "Zwavel totaal", "%", "Zuurgraad en nutriënten", "zwavel totaal", "%"),
    TemplateField("zwavel_beschikbaar", "Zwavel beschikbaar", "mg S/kg", "Zuurgraad en nutriënten", "zwavel beschikbaar", "mg S/kg"),
    TemplateField("kalium_voorraad", "Kalium voorraad", "mg K2O/kg", "Zuurgraad en nutriënten", "k-bodemvoorraad", "mg K2O/kg"),
    TemplateField("magnesium_voorraad", "Magnesium voorraad", "mg/kg", "Zuurgraad en nutriënten", "mg-bodemvoorraad", "mg/kg"),
    TemplateField("calcium_beschikbaar", "Calcium beschikbaar", "mmol Ca/L", "Zuurgraad en nutriënten", "calcium beschikbaar", "mmol Ca/L"),
    TemplateField("natrium_beschikbaar", "Natrium beschikbaar", "mg Na/kg", "Zuurgraad en nutriënten", "natrium beschikbaar", "mg Na/kg"),
    TemplateField("zink_beschikbaar", "Zink beschikbaar", "µg/kg", "Zuurgraad en nutriënten", "zn-plantbeschikbaar", "ug/kg"),
    TemplateField("koper_beschikbaar", "Koper beschikbaar", "µg/kg", "Zuurgraad en nutriënten", "cu-plantbeschikbaar", "ug/kg"),

    TemplateField("cec", "CEC", "mmol+/kg", "Kationenuitwisseling (CEC)", "cec", "mmol+/kg"),
    TemplateField("cec_totaal", "CEC-bezetting totaal", "%", "Kationenuitwisseling (CEC)", "cec bezetting totaal", "%"),
    TemplateField("cec_calcium", "CEC-bezetting calcium", "%", "Kationenuitwisseling (CEC)", "cec bezetting calcium", "%"),
    TemplateField("cec_kalium", "CEC-bezetting kalium", "%", "Kationenuitwisseling (CEC)", "cec bezetting kalium", "%"),
    TemplateField("cec_magnesium", "CEC-bezetting magnesium", "%", "Kationenuitwisseling (CEC)", "cec bezetting magnesium", "%"),
)
FIELDS_BY_KEY = {field.key: field for field in FIELDS}

HELP_LINES = (
    "Vul per monster één kolom in: de monsternaam in de bovenste rij, daaronder de waarden.",
    "Laat een cel leeg als de waarde niet gemeten is. Een lege waarde telt niet als nul.",
    "Gebruik de eenheid in kolom B. Een komma of punt als decimaalteken mag; '<0,5' (onder de rapportagegrens) ook.",
    "Korrelverdeling: neem de notatie over die het labrapport gebruikt. Een rapport met '% min. delen' of '/ minerale delen' hoort bij 'cumulatief, % van de minerale delen'; '% ds' of '% (m/m) ds' bij 'cumulatief, % van de droge stof'.",
    "Cumulatief betekent: het percentage dat kleiner is dan de genoemde maat. Vul alleen de maten in die het rapport geeft; de waarden lopen op met de maat.",
    "Heeft u alleen lutum, silt en zand, gebruik dan het eerste blok (% van de minerale delen kleiner dan 2 mm; samen ongeveer 100). Vul lutum, lutum + silt, of lutum + silt + zand in. Gebruik niet tegelijk ook de cumulatieve reeks op minerale delen.",
    "Een apart gemeten lutum (pipet of gravimetrisch) mag naast een reeks staan, zoals in veel labrapporten; die meting gaat dan voor.",
    "De korrelverdeling op droge stof wordt berekend uit organische stof (of gloeiverlies), kalk en grof materiaal, zoals bij een labrapport.",
    "Verander de kolommen A tot en met C niet; het systeem herkent de regels aan de verborgen kolom C.",
)

_NUMBER = re.compile(r"^\s*([<>≤≥]=?)?\s*(\d+(?:[.,]\d+)?|[.,]\d+)\s*$")


class TemplateError(ValueError):
    """The workbook is not a valid filled-in template; messages name the cell."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def write_template(samples: dict[str, dict[str, object]] | None = None) -> bytes:
    """The template workbook, optionally filled with {sample name: {field key: value}}."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Protection
    from openpyxl.utils import get_column_letter

    samples = samples or {}
    unknown = sorted({key for values in samples.values() for key in values} - FIELDS_BY_KEY.keys())
    if unknown:
        raise TemplateError([f"Onbekende parameter: {key}" for key in unknown])

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    bold = Font(bold=True)
    group_fill = PatternFill("solid", fgColor="E8F0E8")
    input_fill = PatternFill("solid", fgColor="FFFBEA")
    unlocked = Protection(locked=False)
    columns = max(SAMPLE_COLUMNS, len(samples))

    ws.cell(1, 1, "Parameter").font = bold
    ws.cell(1, 2, "Eenheid").font = bold
    ws.cell(1, 3, KEY_HEADER)
    names = list(samples)
    for offset in range(columns):
        cell = ws.cell(1, FIRST_SAMPLE_COLUMN + offset, names[offset] if offset < len(names) else None)
        cell.font = bold
        cell.fill = input_fill
        cell.protection = unlocked

    row = 2
    group = None
    for field in FIELDS:
        if field.group != group:
            group = field.group
            ws.cell(row, 1, group).font = bold
            for column in range(1, FIRST_SAMPLE_COLUMN + columns):
                ws.cell(row, column).fill = group_fill
            row += 1
        ws.cell(row, 1, field.label)
        ws.cell(row, 2, field.unit_label)
        ws.cell(row, 3, field.key)
        for offset in range(columns):
            value = samples[names[offset]].get(field.key) if offset < len(names) else None
            cell = ws.cell(row, FIRST_SAMPLE_COLUMN + offset, value)
            cell.protection = unlocked
            cell.alignment = Alignment(horizontal="right")
        row += 1

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].hidden = True
    for offset in range(columns):
        ws.column_dimensions[get_column_letter(FIRST_SAMPLE_COLUMN + offset)].width = 16
    ws.freeze_panes = ws.cell(2, FIRST_SAMPLE_COLUMN)
    # Protection without a password: it stops accidental edits to the labels,
    # units and keys, not a determined user.
    ws.protection.sheet = True
    ws.protection.formatColumns = False

    help_ws = wb.create_sheet(HELP_SHEET_NAME)
    help_ws.column_dimensions["A"].width = 110
    for index, line in enumerate(HELP_LINES, start=1):
        help_ws.cell(index, 1, line).alignment = Alignment(wrap_text=True)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def rename_samples(content: bytes, renames: dict[str, str]) -> bytes:
    """The workbook with sample names in the header row replaced ({old: new})."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(content))
    ws = wb[SHEET_NAME]
    for cell in ws[1][FIRST_SAMPLE_COLUMN - 1:]:
        name = str(cell.value).strip() if _filled(cell.value) else ""
        if name in renames:
            cell.value = renames[name]
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# An .xlsx is a zip file, so a few MB on upload can unpack to gigabytes. The
# site's template filled in for 200 samples unpacks to under 1 MB.
MAX_UNPACKED_BYTES = 50 * 1024 * 1024


def check_unpacked_size(content: bytes) -> None:
    """Refuse a workbook that would unpack to more than MAX_UNPACKED_BYTES.

    The declared sizes are enough: zipfile, which openpyxl reads through,
    never returns more than a member's declared size.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            unpacked = sum(member.file_size for member in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise TemplateError(["Het bestand is geen leesbaar Excel-bestand (BadZipFile)."]) from exc
    if unpacked > MAX_UNPACKED_BYTES:
        raise TemplateError([
            f"Het bestand pakt uit tot {unpacked // (1024 * 1024)} MB; een ingevulde template "
            f"is hooguit {MAX_UNPACKED_BYTES // (1024 * 1024)} MB. Gebruik de template van de site."
        ])


def read_template(content: bytes) -> pd.DataFrame:
    """Rows (sample_id, parameter, value, unit, source_format) from a filled-in template."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    check_unpacked_size(content)
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:
        raise TemplateError([f"Het bestand is geen leesbaar Excel-bestand ({type(exc).__name__})."]) from exc
    if SHEET_NAME not in wb.sheetnames:
        raise TemplateError([f"Het werkblad '{SHEET_NAME}' ontbreekt; gebruik de template van de site."])
    grid = [list(row) for row in wb[SHEET_NAME].iter_rows(values_only=True)]
    if not grid or len(grid[0]) < 3 or grid[0][2] != KEY_HEADER:
        raise TemplateError(["Dit bestand is geen (actuele) template van de site; download de template opnieuw."])

    problems: list[str] = []
    header = grid[0]
    keyed_rows = [(index, row) for index, row in enumerate(grid[1:], start=2) if len(row) > 2 and row[2]]
    seen: set[str] = set()
    for index, row in keyed_rows:
        if row[2] not in FIELDS_BY_KEY:
            problems.append(f"Rij {index}: onbekende parameter '{row[2]}'.")
        elif row[2] in seen:
            problems.append(f"Rij {index}: '{FIELDS_BY_KEY[row[2]].label.strip()}' staat er twee keer in.")
        seen.add(row[2])

    samples: dict[str, dict[str, str]] = {}
    for column in range(FIRST_SAMPLE_COLUMN - 1, len(header)):
        letter = get_column_letter(column + 1)
        values = {
            row[2]: (index, row[column])
            for index, row in keyed_rows
            if row[2] in FIELDS_BY_KEY and column < len(row) and _filled(row[column])
        }
        name = str(header[column]).strip() if _filled(header[column]) else ""
        if not values:
            continue
        if not name:
            problems.append(f"Kolom {letter} heeft waarden maar geen monsternaam in rij 1.")
            continue
        if name in samples:
            problems.append(f"Monsternaam '{name}' staat in meer dan één kolom.")
            continue
        parsed: dict[str, str] = {}
        for key, (index, raw) in values.items():
            text = _value_text(raw)
            if text is None:
                problems.append(f"Cel {letter}{index}: '{raw}' is geen getal.")
            else:
                parsed[key] = text
        samples[name] = parsed

    if not problems and not samples:
        problems.append("Er staan geen monsters met waarden in de template.")
    rows: list[dict] = []
    for name, values in samples.items():
        try:
            rows.extend(sample_rows(name, values))
        except TemplateError as exc:
            problems.extend(exc.problems)
    if problems:
        raise TemplateError(problems)
    return pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit", "source_format"])


def sample_rows(name: str, values: dict[str, str]) -> list[dict]:
    """Matcher input rows for one sample; grain fractions become the cumulative series."""
    _check_series(name, values)
    rows = [
        _row(name, FIELDS_BY_KEY[key].alias, text, FIELDS_BY_KEY[key].unit)
        for key, text in values.items()
        if FIELDS_BY_KEY[key].alias
    ]
    for size_um, cumulative in _cumulative_series(name, values).items():
        rows.append(_row(name, f"korrelgroottefractie < {size_um} um / minerale delen", _number_text(cumulative), "%"))
    return rows


def _check_series(name: str, values: dict[str, str]) -> None:
    """Refuse a series that cannot be a cumulative curve, and two notations of
    the same mineral-parts series at once."""
    problems = []
    simple = [key for key in ("lutum", "silt", "zand", "zand_63_250", "zand_250_2000") if key in values]
    if simple and any(f"cum_md_{size}" in values for size in SIEVE_SIZES_UM):
        problems.append(
            f"{name}: vul lutum/silt/zand óf de cumulatieve reeks op minerale delen in, niet allebei."
        )
    for prefix, group in (("cum_md", CUM_MD_GROUP), ("cum_ds", CUM_DS_GROUP)):
        points = []
        for size in SIEVE_SIZES_UM:
            key = f"{prefix}_{size}"
            if key not in values:
                continue
            number = _plain_number(values[key])
            if number is None or not 0 <= number <= 100:
                problems.append(f"{name}: {group.split(': ')[1]} {_sieve_label(size)} moet een getal van 0 tot 100 zijn.")
            else:
                points.append((size, number))
        for (small, low), (large, high) in zip(points, points[1:]):
            if high < low:
                problems.append(
                    f"{name}: in de reeks '{group.split(': ')[1]}' is {_sieve_label(large)} ({_number_text(high)}) "
                    f"kleiner dan {_sieve_label(small)} ({_number_text(low)}); een cumulatieve reeks loopt op."
                )
    if problems:
        raise TemplateError(problems)


def _cumulative_series(name: str, values: dict[str, str]) -> dict[int, float]:
    """% of the mineral parts smaller than each size, from the simple fractions."""
    grain = {}
    for key in ("lutum", "silt", "zand", "zand_63_250", "zand_250_2000"):
        if key in values:
            number = _plain_number(values[key])
            if number is None or not 0 <= number <= 100:
                raise TemplateError([f"{name}: {FIELDS_BY_KEY[key].label.strip()} moet een getal van 0 tot 100 zijn."])
            grain[key] = number

    lutum, silt, zand = grain.get("lutum"), grain.get("silt"), grain.get("zand")
    fine, coarse = grain.get("zand_63_250"), grain.get("zand_250_2000")
    if zand is None and fine is not None and coarse is not None:
        zand = fine + coarse
    elif zand is not None and fine is not None and coarse is not None and abs(fine + coarse - zand) > GRAIN_SUM_TOLERANCE:
        raise TemplateError([f"{name}: 63–250 µm + 250 µm–2 mm ({_number_text(fine + coarse)}) wijkt af van zand ({_number_text(zand)})."])
    if (silt is not None and lutum is None) or (zand is not None and silt is None):
        raise TemplateError([f"{name}: vul lutum, lutum + silt, of lutum + silt + zand in (zie het blad '{HELP_SHEET_NAME}')."])

    series: dict[int, float] = {}
    if lutum is not None:
        series[2] = lutum
    if silt is not None:
        series[63] = lutum + silt
    if zand is not None:
        series[2000] = lutum + silt + zand
        if fine is not None:
            series[250] = lutum + silt + fine
        elif coarse is not None:
            series[250] = series[2000] - coarse
    return series


def _row(sample: str, parameter: str, value: str, unit: str | None) -> dict:
    return {"sample_id": sample, "parameter": parameter, "value": value, "unit": unit or "", "source_format": SOURCE_FORMAT}


def _filled(cell: object) -> bool:
    return cell is not None and str(cell).strip() != ""


def _value_text(raw: object) -> str | None:
    """The value as the matcher's text input, or None when it is not a number."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return _number_text(float(raw))
    text = str(raw).strip()
    return text if _NUMBER.match(text) else None


def _plain_number(text: str) -> float | None:
    match = _NUMBER.match(text)
    if not match or match.group(1):
        return None
    return float(match.group(2).replace(",", "."))


def _number_text(value: float) -> str:
    return f"{value:.10g}"
