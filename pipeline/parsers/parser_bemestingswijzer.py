"""
parser_bemestingswijzer.py
--------------------------
Deterministic parser for Eurofins Agro BemestingsWijzer reports.

Format characteristics (with sort=True):
  - Key-value layout: one sample per set of pages (NOT columnar)
  - Sample ID is a 7-8 digit number at the top of each data page: "14777333"
  - Lab results page has header:
      "Methode   Resultaat   Eenheid   Methode   RvA"
  - Data rows come in TWO formats:

    Format A — lab results page (value BEFORE unit):
      "Analyse   N-totale bodemvoorraad   3830   mg N/kg   Em: NIRS   Q"
      "           S-plantbeschikbaar       267,0   mg S/kg   Em: CCL3"

    Format B — summary page (value AFTER unit):
      "               Slib (<16 µm)      %                   29"
      "               CEC-bezetting     %                   100                > 95"
      "               Vochthoudend vermogen mm 44"
      "               Ca-bezetting      %                   83                  80 - 90"

  - Left column can be "Analyse" or "resultaten" or blank (continuation)
  - Dutch comma decimals: "267,0", "0,5", "5,8"
  - Special: "ind)" marker for indicative values
  - Some params appear without unit: "Zuurgraad (pH)   6,6   Em: NIRS"
  - Dual P-bodemvoorraad: one in mg P2O5/100 g, one in mg P/100 g
  - Wrapped inside Analytico certificate pages → data pages detected by
    presence of the header and 7-digit sample ID
"""

import re
from typing import List

import pandas as pd


# ── Sample ID Detection ──────────────────────────────────────────────────

_SAMPLE_ID_RE = re.compile(r"^\s*(\d{7,8})(?:[/\s].*)?$", re.MULTILINE)


def _find_sample_id_on_page(page_text: str) -> str | None:
    """Find the 7-8 digit sample ID that appears at the top of BW data pages."""
    m = _SAMPLE_ID_RE.search(page_text[:500])  # Only check top of page
    return m.group(1) if m else None


def _is_bw_data_page(page_text: str) -> bool:
    """Check if this page contains BemestingsWijzer data (lab results or summary)."""
    lower = page_text.lower()
    has_sample_id = _find_sample_id_on_page(page_text) is not None

    if not has_sample_id:
        return False

    # Lab results page: has "Resultaat" + "Eenheid" + "Methode" header
    if "resultaat" in lower and "eenheid" in lower and "methode" in lower:
        return True

    # Summary page type A: bezetting/C/N/Slib block
    if any(ind in lower for ind in ["bezetting", "c/n-ratio", "slib (<16", "c/s-ratio"]):
        return True

    # Summary page type B: biological / hydrological block
    # (Vochthoudend vermogen, Microbiële biomassa, Schimmel/bacterie-ratio)
    if any(ind in lower for ind in ["vochthoudend", "microbiële biomassa", "schimmel/bacterie"]):
        return True

    return False


# ── Known Units ──────────────────────────────────────────────────────────

_KNOWN_UNITS = [
    "mg N/kg", "mg S/kg", "mg P/kg", "mg K/kg",
    "mg Mg/kg", "mg Ca/kg", "mg Na/kg", "mg Al/kg",
    "mg P2O5/100 g", "mg P/100 g",
    "mmol+/kg", "mmol Ca/l", "mmol Mg/l",
    "mg C/kg", "mg N/kg",
    "kg/m3", "mm", "%",
    "rapportcijfer",
]

_UNIT_RE = re.compile(
    r"(" + "|".join(
        re.escape(u) for u in sorted(_KNOWN_UNITS, key=len, reverse=True)
    ) + r")",
    re.IGNORECASE,
)

# kg/ha units: these are summary advisory figures, not raw lab measurements — skip them
_HA_UNIT_RE = re.compile(r"\bkg\s*/\s*ha\b", re.IGNORECASE)

# N-leverend vermogen is the one per-hectare row that is scored: it is a value
# Agro calculates, not a stock re-expressed per ha. "kg N/ha" stays out of
# _KNOWN_UNITS so the per-ha stock rows next to it (N-totale bodemvoorraad
# kg N/ha, P-bodemvoorraad kg P/ha ...) do not parse under the mg/kg rows' names.
_N_LEVEREND_RE = re.compile(
    r"^(N-leverend vermogen)\s+(kg N/ha)\s+([<>]?\s*\d+(?:[.,]\d+)?)\b", re.IGNORECASE
)


def _normalise_value(text: str) -> str:
    v = text.strip()
    v = re.sub(r"<\s+", "<", v)
    v = re.sub(r">\s+", ">", v)
    v = v.replace(",", ".")
    return v


# ── Line Classification ─────────────────────────────────────────────────

_SKIP_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"^\s*\d{7,8}(?:[/\s].*)?$"),                    # Sample ID line
    re.compile(r"Methode\s+Resultaat\s+Eenheid", re.I),      # Column header
    re.compile(r"Rapport\s*$", re.I),
    re.compile(r"Dit rapport is", re.I),
    re.compile(r"Op al onze", re.I),
    re.compile(r"Eurofins Agro", re.I),
    re.compile(r"Eurofins Analytico", re.I),
    re.compile(r"www\.eurofins", re.I),
    re.compile(r"Binnenhaven|Gildeweg", re.I),
    re.compile(r"ingeschreven in het", re.I),
    re.compile(r"Uw klantnummer", re.I),
    re.compile(r"Pagina:", re.I),
    re.compile(r"Totaal aantal pagi", re.I),
    re.compile(r"Rapportidentificatie", re.I),
    re.compile(r"^\s*\d+/\d+,", re.I),                       # Report ID line
    re.compile(r"De op pagina", re.I),
    re.compile(r"De resultaten zijn", re.I),
    re.compile(r"De resultaten hebben", re.I),
    re.compile(r"Alle verrichtingen", re.I),
    re.compile(r"Het monster is", re.I),
    re.compile(r"De start van", re.I),
    re.compile(r"vinden op www", re.I),
    re.compile(r"Q\s+Methode geaccrediteerd", re.I),
    re.compile(r"Em:\s+Eigen methode", re.I),
    re.compile(r"ind\)\s+Resultaat", re.I),
    re.compile(r"aansprakelijk", re.I),
    re.compile(r"dienstverlening", re.I),
    re.compile(r"H\.A\.C\. Martin", re.I),
    re.compile(r"Managing Director", re.I),
    re.compile(r"vrijgegeven", re.I),
    # Summary page boilerplate
    re.compile(r"Streeftraject\b", re.I),                     # Column header on summary
    re.compile(r"BemestingsWijzer\b", re.I),
    re.compile(r"Bemestingsadviezen", re.I),
    re.compile(r"Wetgeving\b", re.I),
    re.compile(r"Gewasgericht advies", re.I),
    re.compile(r"Bodemgericht advies", re.I),
    re.compile(r"kg/ha\b", re.I),                             # Advisory kg/ha lines
    re.compile(r"Fosfaat\s*\(P2O5\)", re.I),                 # Advisory table rows
    re.compile(r"Kali\s*\(K2O\)", re.I),
    re.compile(r"Calcium\s*\(CaO\)", re.I),
    re.compile(r"Magnesium\s*\(MgO\)", re.I),
    re.compile(r"Kalk\s*\(nw\)", re.I),
    re.compile(r"Effectieve org\.stof", re.I),
    re.compile(r"Overige akkerbouw", re.I),
    re.compile(r"Stikstof\s*\(N\)", re.I),
    re.compile(r"Sulfaat\s*\(SO3\)", re.I),
    re.compile(r"Natrium\s*\(Na2O\)", re.I),
    re.compile(r"Eenheid\s+Resultaat\s+Streef", re.I),       # Table header row
    re.compile(r"laag\s+vrij laag\s+goed", re.I),            # Rating scale header
    re.compile(r"Resultaat\b.*Streef", re.I),
    re.compile(r"^\s*Chemisch\s*$", re.I),
    re.compile(r"^\s*Fysisch\s*$", re.I),
    re.compile(r"^\s*Biologisch\s*$", re.I),
    re.compile(r"T monstername|T klantenservice|agro@", re.I),
    re.compile(r"^\s*Onderzoek\s+Onderzoek", re.I),
    re.compile(r"Datum monstername.*Datum verslag", re.I),
]


def _should_skip(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    # Skip lines with kg/ha units (advisory not lab data)
    if _HA_UNIT_RE.search(stripped):
        return True
    return any(p.search(stripped) for p in _SKIP_PATTERNS)


# ── Data Row Parser ──────────────────────────────────────────────────────

def _parse_bw_line(line: str) -> dict | None:
    """
    Parse a BemestingsWijzer data row.

    Handles two distinct formats:

    Format A (lab results page — value BEFORE unit):
      "Analyse   N-totale bodemvoorraad   3830   mg N/kg   Em: NIRS   Q"
      Strategy: find unit, value is last numeric token in the text before unit.

    Format B (summary page — value AFTER unit):
      "               Slib (<16 µm)      %                   29"
      "               CEC-bezetting     %                   100                > 95"
      Strategy: find unit, value is first numeric token in text after unit,
      stopping before any streeftraject range (e.g. "> 95" or "80 - 90").
    """
    stripped = line.strip()
    if not stripped:
        return None

    levering = _N_LEVEREND_RE.match(stripped)
    if levering:
        return {
            "parameter": levering.group(1),
            "value": _normalise_value(levering.group(3)),
            "unit": levering.group(2),
        }

    # --- Locate the best unit match ----------------------------------------
    best_match = None
    best_len = 0

    for m in _UNIT_RE.finditer(stripped):
        pos = m.start()
        if pos > 0 and not stripped[pos - 1].isspace():
            continue
        if len(m.group()) > best_len or (
            len(m.group()) == best_len
            and (best_match is None or pos > best_match.start())
        ):
            best_match = m
            best_len = len(m.group())

    # --- No known unit: may be unitless pH, rapportcijfer etc. ------------
    if best_match is None:
        em_match = re.search(r"\s+(Em:|PAL\d|Cf:|PHC)", stripped)
        if em_match:
            left = stripped[: em_match.start()].strip()
            unit = ""
            return _extract_format_a(left, unit)

        # Fallback: unitless summary-page parameter (Format B without unit).
        # Pattern: "param_name  {3+ spaces}  value  [{3+ spaces}  streeftraject]"
        # Catches C/N-ratio, Korrelverdeling (D60/D10), and similar dimensionless
        # parameters that appear on the BW summary page without a unit column.
        parts = re.split(r"\s{3,}", stripped)
        if len(parts) >= 2:
            _param = parts[0].strip()
            _val_text = parts[1].strip()
            _val_m = re.match(r"^(<\s*)?([\d]+(?:[.,]\d+)?)\s*$", _val_text)
            if _param and _val_m:
                _raw_val = (_val_m.group(1) or "") + _val_m.group(2)
                return {
                    "parameter": _param,
                    "value": _normalise_value(_raw_val),
                    "unit": "",
                }

        return None

    unit = best_match.group(1)
    left = stripped[: best_match.start()].strip()
    right = stripped[best_match.end() :].strip()

    # Remove "ind)" marker
    left = re.sub(r"\s+ind\)\s*", " ", left)

    # --- Try Format A first (value in left, before the unit) ---------------
    result = _extract_format_a(left, unit)
    if result is not None:
        return result

    # --- Fall back to Format B (value in right, after the unit) ------------
    result = _extract_format_b(left, unit, right)
    return result


def _extract_format_a(left: str, unit: str) -> dict | None:
    """
    Format A: "[category]  param_name  value"  — value is last token of *left*.
    """
    parts = re.split(r"\s{2,}", left)
    if len(parts) < 2:
        return None

    last = parts[-1].strip()
    val_match = re.match(r"^[<>]?\s*\d+(?:[.,]\d+)?$", last)
    if not val_match:
        return None

    value = _normalise_value(last)
    param_text = " ".join(parts[:-1])
    param_text = re.sub(r"^(?:Analyse|resultaten)\s+", "", param_text, flags=re.I)
    param = param_text.strip()

    if not param:
        return None

    return {"parameter": param, "value": value, "unit": unit}


def _extract_format_b(left: str, unit: str, right: str) -> dict | None:
    """
    Format B: "param_name  [unit]  value  [streeftraject]"  — value is first token of *right*.

    The right side after the unit looks like:
      "                   29"            → value 29, no streeftraject
      "                   100                > 95"   → value 100, streeftraject "> 95"
      "                   83                  80 - 90"→ value 83, streeftraject "80 - 90"
      "                   < 0,1               < 1,0"  → value <0.1, skip
    """
    if not right:
        return None

    # Strip leading whitespace and grab the first value-like token.
    # A streeftraject looks like "> 95" or "80 - 90" or "< 1,0" — we stop before those.
    # The actual measurement is a simple number (possibly with < prefix).
    val_m = re.match(r"^\s*(<\s*)?([\d]+(?:[.,]\d+)?)", right)
    if not val_m:
        return None

    raw_val = (val_m.group(1) or "") + val_m.group(2)
    value = _normalise_value(raw_val)

    # Derive parameter name from left: strip category prefix
    parts = re.split(r"\s{2,}", left)
    param_text = " ".join(parts)
    param_text = re.sub(r"^(?:Analyse|resultaten)\s+", "", param_text, flags=re.I)
    param = param_text.strip()

    if not param:
        return None

    return {"parameter": param, "value": value, "unit": unit}


# ── Main Parser ──────────────────────────────────────────────────────────

def parse_bemestingswijzer(pages: List[str]) -> pd.DataFrame:
    """
    Parse a BemestingsWijzer report from page texts.

    Parameters
    ----------
    pages : list[str]
        Page texts (already filtered to data pages only).

    Returns
    -------
    pd.DataFrame
        Long-format: sample_id, parameter, value, unit
    """
    rows = []
    samples_found = set()

    for page in pages:
        if not _is_bw_data_page(page):
            continue

        sample_id = _find_sample_id_on_page(page)
        if not sample_id:
            continue

        samples_found.add(sample_id)

        for line in page.split("\n"):
            if _should_skip(line):
                continue

            parsed = _parse_bw_line(line)
            if parsed is None:
                continue

            rows.append({
                "sample_id": sample_id,
                "parameter": parsed["parameter"],
                "value": parsed["value"],
                "unit": parsed["unit"],
            })

    if not samples_found:
        print("      ⚠️  BemestingsWijzer parser: no data pages found")
        return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    print(f"      Found {len(samples_found)} samples: {sorted(samples_found)}")

    # ── Targeted Slib (<16 µm) extraction ────────────────────────────────
    # "Slib (<16 µm)" only appears on the summary page in Format B layout
    # (value after unit, no Em: method suffix). The general Format B parser
    # may miss it if the PDF extractor splits the line across newlines or
    # renders the µ character unexpectedly. A dedicated multi-line regex is
    # more robust and won't interfere with the dedup step below.
    _SLIB_RE = re.compile(
        r"[Ss]lib\s*\(<?\s*16\s*[µu]m\).*?%\s+(\d+(?:[.,]\d+)?)",
        re.IGNORECASE | re.DOTALL,
    )
    for page in pages:
        if not _is_bw_data_page(page):
            continue
        sample_id = _find_sample_id_on_page(page)
        if not sample_id:
            continue
        m = _SLIB_RE.search(page)
        if m:
            rows.append({
                "sample_id": sample_id,
                "parameter": "Slib (<16 µm)",
                "value": _normalise_value(m.group(1)),
                "unit": "%",
            })

    df = pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit"])

    # Deduplicate: if the same (sample, param, unit) appears on both summary and
    # lab-results page, keep the lab-results value (first occurrence in page order,
    # which is later in the PDF for BW reports).
    df = df.drop_duplicates(subset=["sample_id", "parameter", "unit"], keep="last")
    df = df.reset_index(drop=True)

    print(f"      Extracted {len(df)} rows from BemestingsWijzer parser")
    return df
