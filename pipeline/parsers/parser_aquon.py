"""
parser_aquon.py
---------------
Deterministic parser for AQUON lab reports.

A single PDF may bundle multiple separate sample reports back to back
(different Monsterpuntcode/Monsternummer/Rapportnummer each). Every data
page — including the first page of each embedded report — repeats
"Rapportnummer: R<digits> / N  Pagina X van Y" in its header, so pages are
first grouped by contiguous Rapportnummer runs (see
`_split_pages_by_report`) and each group is parsed independently as its
own single-sample report.

Format characteristics (with sort=True):
  - Data rows are horizontal single lines:
      "S  Droge stof                                                  30.4  %            Niet van toepassing"
      "Q  aluminium                                          16000  mg/kg          t.o.v. drooggewicht"
  - Pattern: [accred]  parameter_name   value  unit   hoedanigheid   [norm_refs]
  - Section headers: "Droge stof + gloeirest", "Metalen", "Nutriënten", etc.
  - Monsternummer on data pages: "Monsternummer                 25-109633"
  - Hoedanigheid (qualifier) follows unit: "uitgedrukt in stikstof / drooggewicht"
  - Accreditation: S, Q, or blank
  - Values use periods for decimals, < for detection limits
"""

import re
from typing import List

import pandas as pd


# ── Sample ID ────────────────────────────────────────────────────────────

_MONSTERNUMMER_RE = re.compile(
    r"Monsternummer\s+([\w-]+)", re.IGNORECASE
)


def _extract_sample_id(pages: List[str]) -> str | None:
    """Find the sample ID (Monsternummer) from the report pages."""
    for page in pages:
        m = _MONSTERNUMMER_RE.search(page)
        if m:
            return m.group(1).strip()
    return None


# ── Multi-report Splitting ──────────────────────────────────────────────
#
# A single AQUON PDF can bundle several distinct sample reports. Every data
# page of a given report repeats "Rapportnummer: R<digits> / N" in its
# header, so we use that (not Monsternummer, which only appears once per
# report) as the boundary signal to group pages back into per-report chunks.

_RAPPORTNUMMER_RE = re.compile(r"Rapportnummer:\s*(R\d+)", re.IGNORECASE)


def _split_pages_by_report(pages: List[str]) -> List[List[str]]:
    """
    Group pages into contiguous runs that share the same Rapportnummer.

    Pages without a Rapportnummer match are treated as a continuation of
    whatever report is currently open (defensive fallback). If zero or one
    distinct Rapportnummer is found across all pages, the original single
    group is returned unchanged — preserving current behavior exactly for
    every single-sample AQUON PDF.
    """
    codes = [None] * len(pages)
    for i, page in enumerate(pages):
        m = _RAPPORTNUMMER_RE.search(page)
        if m:
            codes[i] = m.group(1).strip()

    distinct_codes = {c for c in codes if c is not None}
    if len(distinct_codes) <= 1:
        return [pages]

    groups: List[List[str]] = []
    current_group: List[str] = []
    current_code = None
    for page, code in zip(pages, codes):
        if code is not None and code != current_code and current_group:
            groups.append(current_group)
            current_group = []
        if code is not None:
            current_code = code
        current_group.append(page)
    if current_group:
        groups.append(current_group)

    print(f"      📑 Detected {len(groups)} AQUON report(s) bundled in this file.")
    return groups


# ── Data Row Parsing ─────────────────────────────────────────────────────

# Accreditation flags at line start
_ACCRED_RE = re.compile(r"^([SQ])\s{2,}", re.IGNORECASE)

# Known units for Aquon
_AQUON_UNITS = [
    "mg/kg", "ug/kg", "µg/kg", "g/kg",
    "%", "DIMSLS", "oC", "°C",
]
_UNIT_RE = re.compile(
    r"(" + "|".join(re.escape(u) for u in sorted(_AQUON_UNITS, key=len, reverse=True)) + r")",
    re.IGNORECASE,
)

# Lines to skip
_SKIP_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"Rapportnummer:", re.I),
    re.compile(r"Pagina \d+ van \d+", re.I),
    re.compile(r"Monsternummer", re.I),
    re.compile(r"Monsterpuntcode", re.I),
    re.compile(r"Monsterpuntomschrijving", re.I),
    re.compile(r"Matrix\b", re.I),
    re.compile(r"Type bemonstering", re.I),
    re.compile(r"Soort onderzoek", re.I),
    re.compile(r"Contramonster", re.I),
    re.compile(r"Monsternemingsdatum", re.I),
    re.compile(r"Begindatum", re.I),
    re.compile(r"Einddatum", re.I),
    re.compile(r"Ontvangstdatum", re.I),
    re.compile(r"Vrijgavedatum", re.I),
    re.compile(r"Opmerking klant", re.I),
    re.compile(r"BRL Certificaat", re.I),
    re.compile(r"Monsternemer", re.I),
    re.compile(r"Parameteromschrijving", re.I),
    re.compile(r"^\s*(Gravimetrie|Volumetrie|Spectrofotometrie|Potentiometrie|Discreetanalyser|Inductie|Gaschromatografie|Infrarood)", re.I),
    re.compile(r"AQUON\s*$", re.I),
    re.compile(r"Eurofins", re.I),
    re.compile(r"Overzicht opmerkingen", re.I),
    re.compile(r"Overzicht normen", re.I),
    re.compile(r"^\s*\d+\s+(Analyse|Voorbehandeling)", re.I),  # Norm reference lines
    re.compile(r"^\s*Legenda", re.I),
    re.compile(r"De met een", re.I),
    re.compile(r"Afkorting bij", re.I),
    re.compile(r"Bezoekadres|Postadres", re.I),
    re.compile(r"^\s*AQUON is geaccrediteerd", re.I),
    re.compile(r"De verklaring van", re.I),
    re.compile(r"onze werkzaamheden", re.I),
    re.compile(r"activiteiten zoals", re.I),
    re.compile(r"monsters, inclusief", re.I),
    re.compile(r"Normen\s+Opm", re.I),  # Column header
    re.compile(r"Resultaat\s+Eenheid", re.I),  # Column header
    # Administrative / field-sampling rows that are not chemical parameters
    re.compile(r"Bemonstering\s+OLN", re.I),
    re.compile(r"Deelmonster\b", re.I),
    re.compile(r"P/Fe-ratio", re.I),                          # Section header, not data row
    re.compile(r"Aantal deelmonsters", re.I),
    re.compile(r"Veldflex", re.I),
]

# Section headers (contain no data — these are section TITLES not parameter names)
_SECTION_HEADERS = [
    "droge stof + gloeirest", "metalen", "nutriënten", "minerale olie",
    "organische stof", "ph (lab)", "ocb,pcb en pak", "ocb, pcb en pak",
    "zeefkromme", "toc", "pfas",
    "perfluorverbindingen",
]


def _should_skip(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    lower = stripped.lower()
    # Section headers
    if any(lower.startswith(h) or lower == h for h in _SECTION_HEADERS):
        return True
    return any(p.search(stripped) for p in _SKIP_PATTERNS)


def _parse_aquon_line(line: str) -> dict | None:
    """
    Parse a single Aquon data row.

    Format: "[S|Q]  parameter_name   value  unit  hoedanigheid  norm_refs"
    The challenge: parameter name can contain spaces, value is numeric,
    unit is known, and hoedanigheid follows.

    Strategy: find the first numeric value token, then the unit after it.
    Everything before the value is [accred +] parameter name.
    """
    stripped = line.strip()
    if not stripped:
        return None

    # Strip accreditation flag
    accred_match = _ACCRED_RE.match(stripped)
    if accred_match:
        rest = stripped[accred_match.end():]
    else:
        rest = stripped

    # Aquon layout: param_name   value   unit   hoedanigheid   norm_refs
    # Strategy: find a unit pattern, then the value is the token immediately before it.
    # The unit must be preceded by whitespace.
    
    # Try all known units, find the best (longest, rightmost) match with whitespace before it
    unit_match = None
    for m in _UNIT_RE.finditer(rest):
        pos = m.start()
        if pos > 0 and not rest[pos - 1].isspace():
            continue
        if unit_match is None or len(m.group()) > len(unit_match.group()):
            unit_match = m
    
    if unit_match:
        before_unit = rest[:unit_match.start()].rstrip()
        unit = unit_match.group(1)
        hoedanigheid = rest[unit_match.end():].strip()
    elif "DIMSLS" in rest or "dimsls" in rest.lower():
        dm_match = re.search(r"DIMSLS", rest, re.IGNORECASE)
        before_unit = rest[:dm_match.start()].rstrip()
        unit = ""
        hoedanigheid = rest[dm_match.end():].strip()
    else:
        return None

    # Value is the last whitespace-separated token in before_unit
    # Must be numeric (optionally with a < detection-limit prefix). The <
    # sometimes lands with its own whitespace before the number (a PDF
    # text-extraction artifact), so it's matched as its own optional group
    # rather than requiring it to be glued to the digits.
    val_match = re.search(r"\s+(<)?\s*(\d+\.?\d*)\s*$", before_unit)
    if not val_match:
        return None

    param = before_unit[:val_match.start()].strip()
    value = (val_match.group(1) or "") + val_match.group(2)

    # Clean up hoedanigheid — remove norm references (numbers at end)
    hoedanigheid = re.sub(r"\s+\d[\d,\s]*$", "", hoedanigheid).strip()
    # Remove accreditation suffixes
    hoedanigheid = re.sub(r"\s+[QS]\s*$", "", hoedanigheid).strip()

    # Resolve Korrelgroottefractie: use hoedanigheid to build full name
    if param.lower() == "korrelgroottefractie" and hoedanigheid:
        lower_h = hoedanigheid.lower()
        # "diameter kleiner dan 63 um / minerale delen"
        m_lt = re.search(r"diameter kleiner dan\s+([\d.,]+)\s*(?:µm|um|micrometer)"
                         r"(\s*/\s*minerale\s+delen)?", lower_h)
        if m_lt:
            t = m_lt.group(1).replace(",", ".")
            t = str(int(float(t))) if float(t) == int(float(t)) else t
            suffix = " / minerale delen" if m_lt.group(2) else ""
            # AQUON's Zeefkromme 2-2000 "diameter kleiner dan 2 um" is the NEN
            # 5753 pipet lutum, reported on the minerale-delen basis even though
            # this row omits the "/ minerale delen" tag. Route it to the _md
            # cumulative series so it is NOT rescaled DS→MD downstream (which
            # would double-count the mineral fraction and inflate lutum ~2x).
            if not m_lt.group(2) and t == "2":
                suffix = " / minerale delen"
            param = f"Korrelgroottefractie < {t} um{suffix}"
        else:
            # "diameter groter dan 2000 um"
            m_gt = re.search(r"diameter groter dan\s+([\d.,]+)\s*(?:µm|um|micrometer)", lower_h)
            if m_gt:
                t = m_gt.group(1).replace(",", ".")
                t = str(int(float(t))) if float(t) == int(float(t)) else t
                param = f"Korrelgroottefractie > {t} um"

    return {
        "parameter": param,
        "value": value,
        "unit": unit,
        "hoedanigheid": hoedanigheid,
    }


# ── Merge-layer metadata extraction ─────────────────────────────────────
#
# Emit __meta_* rows so the sample_merger can build Case A match keys
# without re-parsing PDFs.  These are ignored by match_parameters()
# (LLM_SKIP_PREFIXES contains "__meta_").

_MONSTERPUNTCODE_RE = re.compile(r"Monsterpuntcode\s+([\w-]+)", re.IGNORECASE)
_OPMERKING_MONSTERNR_RE = re.compile(
    r"gerapporteerd\s+onder\s+monsternummer\s+([\w-]+)", re.IGNORECASE
)


def _extract_aquon_metadata(pages: List[str], sample_id: str) -> list[dict]:
    """
    Extract Case A merge metadata from AQUON pages.
    Returns zero or more __meta_* rows for the sample.
    """
    meta: list[dict] = []
    seen_mpc: set[str] = set()
    seen_opmerking: set[str] = set()

    for page in pages:
        m = _MONSTERPUNTCODE_RE.search(page)
        if m:
            code = m.group(1).strip()
            if code not in seen_mpc:
                meta.append({"sample_id": sample_id, "parameter": "__meta_monsterpuntcode",
                              "value": code, "unit": ""})
                seen_mpc.add(code)

        m2 = _OPMERKING_MONSTERNR_RE.search(page)
        if m2:
            ref = m2.group(1).strip()
            if ref not in seen_opmerking:
                meta.append({"sample_id": sample_id, "parameter": "__meta_opmerking_monsternummer",
                              "value": ref, "unit": ""})
                seen_opmerking.add(ref)

    return meta


# ── Main Parser ──────────────────────────────────────────────────────────

def parse_aquon(pages: List[str]) -> pd.DataFrame:
    """
    Parse an AQUON lab report from page texts.

    A file may bundle multiple distinct sample reports; pages are first
    grouped by Rapportnummer (see `_split_pages_by_report`) so each report
    is parsed independently and rows are never blended across samples.

    Parameters
    ----------
    pages : list[str]
        Page texts (already filtered to data pages only).

    Returns
    -------
    pd.DataFrame
        Long-format: sample_id, parameter, value, unit
    """
    report_groups = _split_pages_by_report(pages)

    frames = [_parse_single_aquon_report(group) for group in report_groups]
    frames = [f for f in frames if not f.empty]

    if not frames:
        return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    df = pd.concat(frames, ignore_index=True)
    if len(report_groups) > 1:
        print(f"      Extracted {len(df)} rows total across {len(frames)} sample(s)")
    return df


def _parse_single_aquon_report(pages: List[str]) -> pd.DataFrame:
    """Parse one AQUON report's pages (assumed to share one Monsternummer)."""
    sample_id = _extract_sample_id(pages)
    if not sample_id:
        print("      ⚠️  Aquon parser: no Monsternummer found")
        return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    print(f"      Found sample: {sample_id}")

    rows = []
    for page in pages:
        for line in page.split("\n"):
            if _should_skip(line):
                continue

            parsed = _parse_aquon_line(line)
            if parsed is None:
                continue

            # Skip temperature readings
            if parsed["parameter"].lower() in ("temperatuur",):
                continue

            rows.append({
                "sample_id": sample_id,
                "parameter": parsed["parameter"],
                "value": parsed["value"],
                "unit": parsed["unit"],
            })

    rows.extend(_extract_aquon_metadata(pages, sample_id))

    df = pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit"])
    print(f"      Extracted {len(df)} rows from Aquon parser")
    return df
