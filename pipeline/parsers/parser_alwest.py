"""
parser_alwest.py
----------------
Deterministic parser for AL-West B.V. (Deventer) soil and sediment certificates.

Two layouts share one geometry (S/A flag, label, unit, one column per sample):
  - Soil certificates (2020, 2023): every page is headed "Opdracht 1313481
    Bodem / Eluaat", one "Eenheid  370243  370244" header per page, a sample
    table "Monsternr.  Monstername  Monster beschrijving", a rotated disclaimer
    down the left margin, and "--" placeholders.
  - Analysis reports (2025): pages are headed "Analyserapport 1637053" and only
    the cover page says "Opdracht 1637053 Waterbodem". Every section repeats
    its header with the sample numbers just above "Eenheid", long labels wrap
    onto a second line, and footnote numbers are printed as small raised text
    right after a value ("28,9" + "1)"). The 2026 reports add a "Fracties
    (sedigraaf)" section that prints "< 2 µm" and "< 16 µm" on % DS and the
    whole cumulative series on % Md DS.
"Opdracht ... Water" marks water samples, which are out of scope. Values use
decimal commas ("91,4", "<0,20"); "++" marks a done pre-treatment.

Page text cannot be used: extraction mixes the rotated disclaimer into the
rows and puts a row's values on separate lines. This parser reads word
positions instead: a value belongs to the row whose label shares its line and
to the sample whose column header, above the row, is nearest.
"""

from __future__ import annotations

import re
from typing import List

import pandas as pd
import pymupdf

_ORDER_RE = re.compile(r"Opdracht\s+(\d+)\s+(\w+)", re.IGNORECASE)
_REPORT_RE = re.compile(r"Analyserapport\s+(\d+)")
_SOIL_KINDS = {"bodem", "waterbodem"}
_SAMPLE_NR_RE = re.compile(r"^\d{6,8}$")
_DATE_RE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}$")
# A footnote mark printed as raised small text: "1)", "5),6)", or the ")" of "*)".
_FOOTNOTE_RE = re.compile(r"^[\d,]*\)(?:,?\d+\))*$")
# Only plain numbers with a decimal comma are read; anything else (a dot that
# could be a thousands separator, text) is skipped rather than guessed.
_VALUE_RE = re.compile(r"^([<>]?)(\d+(?:,\d+)?)$")
_MARKERS = {"--", "++", "*", "*)", "#)"}

# Labels start right of the S/A accreditation flag column (x ~58); the rotated
# disclaimer lies left of x ~54. Both measured on 2020 and 2023 certificates.
_LABEL_X0 = 66.0
_MARGIN_X1 = 55.0
_FLAG_RE = re.compile(r"^[SA]{1,2}$")
_SAME_LINE = 2.5
# In analysis reports the sample numbers sit 6 pt above "Eenheid".
_HEADER_ABOVE = 10.0
# A wrapped label's second line lies 9 pt below its row; rows are 12 pt apart
# or more, so a label-only line closer than this continues the row above.
_WRAP_GAP = 10.5

_COLUMNS = ["sample_id", "parameter", "value", "unit"]
# "% Md DS" after _normalise_unit: percent of the mineral parts.
_MD_UNIT = "% Md ds"


def parse_alwest(file_path: str, page_numbers: List[int]) -> pd.DataFrame:
    """Parse the given 1-based pages of an AL-West PDF into long format."""
    rows: list[dict] = []
    descriptions: dict[str, str] = {}
    report_kinds: dict[str, str | None] = {}
    with pymupdf.open(file_path) as doc:
        for number in page_numbers:
            page = doc[number - 1]
            if not _is_soil_page(doc, number, report_kinds):
                continue
            words = _words(page)
            headers = _column_headers(words)
            if not headers:
                continue
            for _, _, columns in headers:
                descriptions.update(_sample_descriptions(words, {sid for sid, _ in columns}))
            rows.extend(_parse_page(words, headers))

    rows.extend(
        {"sample_id": sid, "parameter": "__meta_monsterreferentie", "value": text, "unit": ""}
        for sid, text in descriptions.items()
    )
    df = pd.DataFrame(rows, columns=_COLUMNS)
    print(f"      Extracted {len(df)} rows from AL-West parser "
          f"({df['sample_id'].nunique() if len(df) else 0} samples)")
    return df


def _is_soil_page(doc, number: int, report_kinds: dict[str, str | None]) -> bool:
    """True for a soil or sediment page; water pages are skipped.

    Soil certificates name the kind on every page. Analysis reports name it
    only on their cover, which precedes the data pages and may not be among
    the selected pages, so it is looked up in the whole PDF.
    """
    text = doc[number - 1].get_text()
    order = _ORDER_RE.search(text)
    if order:
        return order.group(2).lower() in _SOIL_KINDS
    report = _REPORT_RE.search(text)
    if not report:
        return False
    nr = report.group(1)
    if nr not in report_kinds:
        report_kinds[nr] = _cover_kind(doc, number, nr)
        if report_kinds[nr] is None:
            print(f"      AL-West report {nr}: no cover page saying what was analysed; skipped")
    return (report_kinds[nr] or "").lower() in _SOIL_KINDS


def _cover_kind(doc, number: int, report_nr: str) -> str | None:
    """'Waterbodem', 'Water', ... from the cover of an analysis report."""
    cover_re = re.compile(rf"Opdracht\s+{report_nr}\s+(\w+)", re.IGNORECASE)
    for index in range(number - 1, -1, -1):
        m = cover_re.search(doc[index].get_text())
        if m:
            return m.group(1)
    return None


def _words(page) -> list[tuple]:
    """The page's words without footnote marks ("28,91)" becomes "28,9").

    PyMuPDF joins a raised footnote number onto the word it follows, which
    would turn "10" + "4)" into "104)". The marks are found as spans smaller
    than the text on their line and cut off the end of the word.
    """
    marks = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [sp for sp in line["spans"] if sp["text"].strip()]
            if len(spans) < 2:
                continue
            size = max(sp["size"] for sp in spans)
            marks += [
                (sp["bbox"], sp["text"].strip())
                for sp in spans
                if sp["size"] < 0.8 * size and _FOOTNOTE_RE.match(sp["text"].strip())
            ]
    words = []
    for w in page.get_text("words"):
        text = w[4].replace("\u200a", "")
        for (x0, y0, x1, y1), mark in marks:
            inside = x0 >= w[0] - 0.5 and x1 <= w[2] + 0.5 and y0 < w[3] and y1 > w[1]
            if inside and text.endswith(mark):
                text = text[: -len(mark)]
        if text:
            words.append((*w[:4], text))
    return words


def _column_headers(words) -> list[tuple[float, float, list[tuple[str, float]]]]:
    """Every column header on the page, top to bottom.

    Each is (y of "Eenheid", x where units start, [(sample nr, column centre)]).
    The sample numbers share the "Eenheid" line or sit just above it.
    """
    headers = []
    for w in words:
        if w[4] != "Eenheid":
            continue
        columns = [
            (v[4], (v[0] + v[2]) / 2)
            for v in words
            if w[1] - _HEADER_ABOVE < v[1] < w[1] + _SAME_LINE
            and v[0] > w[2] and _SAMPLE_NR_RE.match(v[4])
        ]
        if columns:
            headers.append((w[1], w[0], sorted(columns, key=lambda c: c[1])))
    return sorted(headers)


def _parse_page(words, headers) -> list[dict]:
    """Rows of one page; each line is read with the nearest header above it."""
    rows: list[dict] = []
    section = ""
    previous: tuple[float, list[dict], bool] | None = None   # (y, rows, had a label)
    for line in _lines(words):
        y = line[0][1]
        above = [h for h in headers if h[0] + 5 < y]
        unit_x0 = (above[-1] if above else headers[0])[1]
        heading = _section_heading(line, unit_x0)
        if heading is not None:
            section = heading
            previous = None
            continue
        if not above:
            continue
        _, unit_x0, columns = above[-1]
        wrapped = _wrapped_label(line, unit_x0)
        if wrapped and previous and previous[2] and y - previous[0] < _WRAP_GAP:
            for row in previous[1]:
                row["parameter"] = _join_label(row["parameter"], wrapped)
            previous = (y, previous[1], True)   # a label can run over three lines
            continue
        # The lab names the grain-size method only in the section heading
        # ("Fracties (pipet)"); the matcher reads it from the parameter name
        # to keep a pipette lutum from being overridden.
        suffix = " (pipet)" if "(pipet)" in section.lower() else ""
        parsed = _parse_line(line, unit_x0, columns)
        previous = (y, parsed, bool(_label(line, unit_x0)))
        for row in parsed:
            row["suffix"] = suffix
        rows.extend(parsed)
    for row in rows:
        row["parameter"] = row["parameter"].rstrip("*").rstrip() + row.pop("suffix")
        # Sedigraph reports print "Fractie < 2 µm" twice, on % DS and on % Md DS.
        # Upload deduplicates on (sample, parameter), which would drop the
        # mineral-basis row, so its label names the basis.
        if row["unit"] == _MD_UNIT:
            row["parameter"] += ", minerale delen"
    return rows


def _label(line, unit_x0: float) -> str:
    return " ".join(w[4] for w in line if w[0] >= _LABEL_X0 and w[2] < unit_x0 - 1)


def _wrapped_label(line, unit_x0: float) -> str:
    """The text of a line that only continues the label above, else ''."""
    if any(w[2] >= unit_x0 - 1 or w[0] < _LABEL_X0 for w in line):
        return ""
    return _label(line, unit_x0)


def _join_label(first: str, rest: str) -> str:
    """'Koolwaterstoffractie C10-' + 'C40' -> 'Koolwaterstoffractie C10-C40'."""
    return first + rest if first.endswith("-") else f"{first} {rest}"


def _sample_descriptions(words, sample_ids: set[str]) -> dict[str, str]:
    """Monster beschrijving per sample number, from the table under "Opdracht"."""
    out = {}
    for line in _lines(words):
        first = line[0][4]
        if first in sample_ids and len(line) > 2 and _DATE_RE.match(line[1][4]):
            # Analysis reports add the time of sampling after the date.
            rest = [w[4] for w in line[2:]]
            if rest and _TIME_RE.match(rest[0]):
                rest = rest[1:]
            if rest:
                out[first] = " ".join(rest)
    return out


def _lines(words) -> list[list]:
    """Group words into lines by their top edge, each sorted left to right."""
    lines: list[list] = []
    for w in sorted(words, key=lambda w: (w[1], w[0])):
        if lines and abs(lines[-1][0][1] - w[1]) < _SAME_LINE:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w[0]) for line in lines]


def _section_heading(line, unit_x0: float) -> str | None:
    """Text of a section heading ("Metalen (AS3000)"), None for other lines.

    Headings start in the accreditation-flag column, where data rows only have
    their S or A flag.
    """
    body = [w for w in line if w[0] >= _MARGIN_X1 and w[2] < unit_x0]
    if not body or body[0][0] >= _LABEL_X0 or _FLAG_RE.match(body[0][4]):
        return None
    return " ".join(w[4] for w in body)


def _parse_line(line, unit_x0: float, columns: list[tuple[str, float]]) -> list[dict]:
    """Rows for one printed line; empty when it carries no label or no value."""
    centres = [c for _, c in columns]
    half = (min(b - a for a, b in zip(centres, centres[1:])) / 2) if len(centres) > 1 else 40.0
    # Values never start left of halfway between the unit column and the first
    # sample column; with three wide columns half a column would reach into
    # the unit ("mg/kg DS").
    values_x0 = max(centres[0] - half, (unit_x0 + centres[0]) / 2)

    label = _label(line, unit_x0)
    unit = " ".join(w[4] for w in line if unit_x0 - 3 <= w[0] < values_x0)
    if not label:
        return []

    by_sample: dict[str, list[str]] = {}
    for w in line:
        if w[0] < values_x0:
            continue
        text = w[4].removesuffix("--")
        if text in _MARKERS or not text:
            continue
        m = _VALUE_RE.match(text)
        if not m:
            continue
        centre = (w[0] + w[2]) / 2
        sid, col = min(columns, key=lambda c: abs(c[1] - centre))
        if abs(col - centre) > half:
            continue
        by_sample.setdefault(sid, []).append(m.group(1) + m.group(2).replace(",", "."))

    unit = _normalise_unit(unit)
    # Two readings in one cell means the columns were not separated; skip it.
    return [
        {"sample_id": sid, "parameter": label, "value": vals[0], "unit": unit}
        for sid, vals in by_sample.items()
        if len(vals) == 1
    ]


def _normalise_unit(unit: str) -> str:
    """'% Ds' or '% DS' -> '% (m/m) ds', 'mg/kg Ds' -> 'mg/kg ds'."""
    unit = re.sub(r"\bDS\b", "ds", unit, flags=re.IGNORECASE)
    return "% (m/m) ds" if unit == "% ds" else unit
