"""
parser_synlab.py
----------------
Deterministic parser for SYNLAB Analytics & Services lab reports.

Format characteristics (with sort=True):
  - Multi-sample columnar matrix, very similar to Analytico old
  - Header line: "Analyse  Eenheid  Q  001  002  003  004  005"
  - Q column between Eenheid and values (always S or blank)
  - Units have NO space before ds: "mg/kgds", "µg/kgds", "% vd DS", "gew.-%"
  - Values already use dots for decimals (NOT Dutch commas)
  - Accreditation: single "S" flag in Q column
  - Footnote markers: "1)", "2)" after values
  - Section headers in ALL CAPS: "METALEN", "KORRELGROOTTEVERDELING", etc.
  - Sample mapping: "001  Waterbodem  001-1 001-1 001 (270-320)"
  - "SYNLAB" in footer boilerplate
  - "Blad X van Y" page indicators
  - At most five sample columns per page: a report with more samples repeats
    its pages for 006-010 and so on, each page with its own column header
  - Each page carries "Rapportnummer  12799432 - 1"; one PDF can hold several
    reports, and each report numbers its samples from 001
"""

import re
from typing import List

import pandas as pd


# ── Sample ID Detection ──────────────────────────────────────────────────

# Restricted to one line so the capture cannot run into the next line's digits.
_COLUMN_HEADER_RE = re.compile(
    r"Analyse[ \t]+Eenheid[ \t]+Q[ \t]+((?:\d{3}[ \t]*)+)",
    re.IGNORECASE,
)

_REPORT_NUMBER_RE = re.compile(r"Rapportnummer\s+(\d+)", re.IGNORECASE)


def _page_sample_ids(page: str) -> list[str]:
    """Sample IDs of the columns on this page, from its column header."""
    m = _COLUMN_HEADER_RE.search(page)
    return re.findall(r"\d{3}", m.group(1)) if m else []


def _report_numbers(pages: List[str]) -> list[str]:
    """Distinct report numbers on pages that carry sample columns, in order."""
    seen: list[str] = []
    for page in pages:
        m = _REPORT_NUMBER_RE.search(page)
        if m and _page_sample_ids(page) and m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


# ── Unit / Value Patterns ────────────────────────────────────────────────

_KNOWN_UNITS = [
    "gew.-%",
    "% vd DS", "% vd ds",
    "mg/kgds", "µg/kgds", "ug/kgds",
    "g/kgds",
    "%",
    "g",
]

_UNIT_RE = re.compile(
    r"(" + "|".join(
        re.escape(u) for u in sorted(_KNOWN_UNITS, key=len, reverse=True)
    ) + r")",
    re.IGNORECASE,
)

# Map SYNLAB units to standard pipeline units
_UNIT_NORMALISE = {
    "gew.-%": "% (m/m)",
    "% vd ds": "% (m/m) ds",
    "% vd DS": "% (m/m) ds",
    "mg/kgds": "mg/kg ds",
    "µg/kgds": "µg/kg ds",
    "ug/kgds": "µg/kg ds",
    "g/kgds": "g/kg ds",
}


# ── Line Classification ─────────────────────────────────────────────────

_SKIP_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"Analyse\s+Eenheid\s+Q", re.I),
    re.compile(r"Nummer\s+Monstersoort", re.I),
    re.compile(r"^\d{3}\s+Waterbodem", re.I),
    re.compile(r"^\s*\(AS\d+\)", re.I),
    re.compile(r"Projectnaam|Projectnummer|Rapportnummer", re.I),
    re.compile(r"Orderdatum|Startdatum|Rapportagedatum", re.I),
    re.compile(r"Blad\s+\d+\s+van\s+\d+", re.I),
    re.compile(r"Analyserapport", re.I),
    re.compile(r"SYNLAB", re.I),
    re.compile(r"Paraaf", re.I),
    re.compile(r"gemerkte.*analyses.*geaccrediteerd", re.I),
    re.compile(r"De\s*met\s*S", re.I),
    re.compile(r"DeDe", re.I),  # garbled footer text
    re.compile(r"WERKZAAMHEDEN|VOORWAARDEN|HANDELSREGISTER", re.I),
    re.compile(r"KvK|ROTTERDAM", re.I),
    re.compile(r"GEACCREDITEERD.*RAAD", re.I),
    re.compile(r"Monsterspecificatie", re.I),
]

_SECTION_HEADERS_RE = re.compile(
    r"^\s*(METALEN|KORRELGROOTTEVERDELING|POLYCYCLISCHE|CHLOORBENZENEN|"
    r"CHLOORFENOLEN|POLYCHLOORBIFENYLEN|CHLOORBESTRIJDINGSMIDDELEN|"
    r"MINERALE\s+OLIE|PFAS|PERFLUOR)\s*$",
    re.IGNORECASE,
)

# Continuation lines from multi-line parameter names (no unit, no values)
_CONTINUATION_RE = re.compile(r"^\s*\([^)]*\)\s*$")  # "(0.7 factor)" etc.


def _should_skip(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if _SECTION_HEADERS_RE.match(stripped):
        return True
    if _CONTINUATION_RE.match(stripped):
        return True
    # Skip lines that are just continuation text (no digits = no data)
    if not re.search(r"\d", stripped):
        return True
    return any(p.search(stripped) for p in _SKIP_PATTERNS)


# ── Data Row Parser ──────────────────────────────────────────────────────

def _parse_data_row(line: str, n_samples: int) -> dict | None:
    """
    Parse: "parameter_name  unit  [S]  val1  val2  ...  valN"

    The Q column (S or blank) sits between the unit and the values.
    Values already use dots for decimals.
    Footnote markers like "1)" and "2)" appear after some values.
    """
    stripped = line.strip()
    if not stripped:
        return None

    # Find the unit
    best_match = None
    best_len = 0

    for m in _UNIT_RE.finditer(stripped):
        pos = m.start()
        if pos > 0 and not stripped[pos - 1].isspace():
            continue
        if len(m.group()) > best_len or (len(m.group()) == best_len and
                                          (best_match is None or pos > best_match.start())):
            best_match = m
            best_len = len(m.group())

    if not best_match:
        # Try unitless line (e.g. lines with just "-" as unit)
        dash_match = re.match(r"^(.+?)\s{2,}-\s{2,}S?\s{2,}(.+)$", stripped)
        if dash_match:
            param = dash_match.group(1).strip()
            right = dash_match.group(2).strip()
            unit = ""
        else:
            return None
    else:
        unit_raw = best_match.group(1)
        unit = _UNIT_NORMALISE.get(unit_raw, unit_raw)
        param = stripped[:best_match.start()].strip()
        right = stripped[best_match.end():].strip()

    if not param:
        return None

    # Strip the S accreditation flag from the start of the right side
    right = re.sub(r"^\s*S\s+", "", right)

    # Strip footnote markers from values: "3.291  1)" → "3.291"
    right = re.sub(r"\s*\d+\)\s*", " ", right).strip()

    # Extract values: "<0.03" or "36.8" or "<1" or "0" or "<35"
    value_tokens = re.findall(
        r"<\s*\d+(?:\.\d+)?|\d+(?:\.\d+)?",
        right,
    )

    if not value_tokens:
        return None

    # Normalise detection limits
    values = []
    for v in value_tokens:
        v = re.sub(r"<\s+", "<", v)
        values.append(v)

    if len(values) != n_samples:
        return None

    return {
        "parameter": param,
        "unit": unit,
        "values": values,
    }


# ── Main Parser ──────────────────────────────────────────────────────────

def parse_synlab(pages: List[str]) -> pd.DataFrame:
    """
    Parse a SYNLAB lab report from page texts.

    Parameters
    ----------
    pages : list[str]
        Page texts (already extracted with sort=True).

    Returns
    -------
    pd.DataFrame
        Long-format: sample_id, parameter, value, unit

    Sample IDs are the column numbers ("001"). When the PDF holds more than
    one report they are prefixed with the report number ("12794669-001"),
    because every report numbers its samples from 001. Pages without a sample
    column header (assessment tables, cover letters) are not read.
    """
    reports = _report_numbers(pages)
    prefix_report = len(reports) > 1

    rows = []
    current_report = reports[0] if reports else None
    found_ids: list[str] = []

    for page in pages:
        page_ids = _page_sample_ids(page)
        if not page_ids:
            continue
        m = _REPORT_NUMBER_RE.search(page)
        if m:
            current_report = m.group(1)
        if prefix_report:
            page_ids = [f"{current_report}-{sid}" for sid in page_ids]
        found_ids.extend(sid for sid in page_ids if sid not in found_ids)

        for line in page.split("\n"):
            if _should_skip(line):
                continue

            parsed = _parse_data_row(line, len(page_ids))
            if parsed is None:
                continue

            # Skip non-numeric rows (e.g. "aard van de artefacten" → "geen")
            if all(re.match(r"^[a-zA-Z]", v) for v in parsed["values"]):
                continue

            for sid, val in zip(page_ids, parsed["values"]):
                rows.append({
                    "sample_id": sid,
                    "parameter": parsed["parameter"],
                    "value": val,
                    "unit": parsed["unit"],
                })

    if not found_ids:
        print("      ⚠️  SYNLAB parser: no samples detected")
    else:
        print(f"      Found {len(found_ids)} samples: {found_ids}")

    df = pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit"])
    print(f"      Extracted {len(df)} rows from SYNLAB parser")
    return df
