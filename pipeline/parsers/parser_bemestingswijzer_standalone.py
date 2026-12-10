"""
parser_bemestingswijzer_standalone.py
-------------------------------------
Deterministic parser for standalone Eurofins Agro BemestingsWijzer reports.

These are direct Eurofins Agro reports — NOT wrapped inside an Analytico or
Omegam certificate envelope.  Key differences from wrapped BW
(parser_bemestingswijzer.py):

  - Sample name is a short alphanumeric code ("SMM04") at the top of every
    page, NOT a 7-8 digit numeric ID.
  - Three pages per sample:
      Page 1 — advisory summary (kg/ha rows → skipped) plus physical soil
               properties in % (Format B: value after unit)
      Page 2 — more summary data, plus granulometric (korrelgrootte)
               fractions in a two-column layout on mineral-fraction basis
      Page 3 — lab results (Format A: value before unit), with
               "Methode  Resultaat  Eenheid  Methode  RvA" header
  - Lab-results page reports micro-nutrients in µg element/kg units
  - Korrelgrootte table uses two-column layout with differential fractions
    on mineral-fraction basis ("weergegeven in de minerale delen (granulair)")

Detection (smart_parser_two_pass.detect_format), after the envelope formats:
  - "BemestingsWijzer" anywhere in the text, or
  - "Eurofins Agro" with "N-totale bodemvoorraad" or the
    "Methode  Resultaat  Eenheid  Methode" header
"""

import re
from typing import List

import pandas as pd


# ── Sample Name Extraction ───────────────────────────────────────────────

_NOT_SAMPLE_NAMES = {
    "rapport", "chemisch", "fysisch", "biologisch", "resultaat",
    "methode", "eenheid", "streeftraject", "toelichting", "advies",
    "bemestingswijzer", "pagina", "onderzoek", "contact",
}


_ADDRESS_WORDS = [
    "binnenhaven", "lendeweg", "vincilaan", "wageningen", "postbus",
    "klantnummer", "eurofins", "www.", "agro@",
]


def _is_name_candidate(line: str) -> bool:
    """A short line starting with a letter that is not a header or address."""
    if not line or len(line) > 30 or not line[0].isalpha():
        return False
    lower = line.lower()
    return not any(w in lower for w in [*_NOT_SAMPLE_NAMES, *_ADDRESS_WORDS])


def _find_sample_name(pages: List[str]) -> str | None:
    """
    Find the sample name that appears at the top of multiple pages.

    Handles codes ("SMM04", "BC BW-23-S1") and farm parcel names, which often
    have no digits ("Brunsveld strat.", "achterstuk").

    Strategy: the candidate line found near the top of the most pages wins,
    ties going to the one nearer the top. A one-page report has nothing to
    repeat, so there the first candidate containing a digit is taken.
    """
    from collections import Counter
    pages_with: Counter = Counter()
    best_position: dict[str, int] = {}
    first_with_digit: str | None = None

    for page in pages:
        top = [line.strip() for line in page[:600].split("\n") if line.strip()]
        seen: set[str] = set()
        for position, cand in enumerate(top[:8]):
            if cand in seen or not _is_name_candidate(cand):
                continue
            seen.add(cand)
            pages_with[cand] += 1
            best_position[cand] = min(best_position.get(cand, position), position)
            if first_with_digit is None and any(c.isdigit() for c in cand):
                first_with_digit = cand

    repeated = [c for c, n in pages_with.items() if n >= 2]
    if repeated:
        return max(repeated, key=lambda c: (pages_with[c], -best_position[c]))
    return first_with_digit


# ── Page Classification ──────────────────────────────────────────────────

def _is_data_page(page_text: str) -> bool:
    """Check if this page contains extractable BW data."""
    lower = page_text.lower()

    # Lab results page
    if "resultaat" in lower and "eenheid" in lower and "methode" in lower:
        return True
    # Summary page with physical/chemical data
    if any(k in lower for k in [
        "bezetting", "c/n-ratio", "slib (<16", "c/s-ratio",
        "korrelgrootte", "granulair",
        "microbiële biomassa", "schimmel/bacterie",
    ]):
        return True
    return False


# ── Units ────────────────────────────────────────────────────────────────

_KNOWN_UNITS = [
    # Lab results — macro nutrients / soil properties
    "mg N/kg", "mg S/kg", "mg P/kg", "mg K/kg",
    "mg Mg/kg", "mg Ca/kg", "mg Na/kg", "mg Al/kg",
    "mg P2O5/100 g", "mg P/100 g",
    "mmol+/kg", "mmol Ca/l", "mmol Mg/l",
    "mg C/kg",
    "kg/m3", "mm", "%",
    "rapportcijfer",
    # Lab results — micro nutrients (µg element/kg)
    "µg Si/kg", "µg Fe/kg", "µg Zn/kg", "µg Mn/kg", "µg Cu/kg",
    "µg Co/kg", "µg B/kg", "µg Mo/kg", "µg Se/kg", "µg Ni/kg",
]

_UNIT_RE = re.compile(
    r"(" + "|".join(
        re.escape(u) for u in sorted(_KNOWN_UNITS, key=len, reverse=True)
    ) + r")",
    re.IGNORECASE,
)

# Per-hectare units → advisory figures, not lab data
_HA_UNIT_RE = re.compile(r"\b(?:kg|g|µg|ug)\s*/\s*ha\b", re.IGNORECASE)


def _normalise_value(text: str) -> str:
    v = text.strip()
    v = re.sub(r"<\s+", "<", v)
    v = re.sub(r">\s+", ">", v)
    v = v.replace(",", ".")
    return v


# ── Skip Patterns ────────────────────────────────────────────────────────

_SKIP_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"Rapport\s*$", re.I),
    re.compile(r"BemestingsWijzer\b", re.I),
    re.compile(r"Eurofins\b", re.I),
    re.compile(r"Binnenhaven|Gildeweg|Da Vincilaan", re.I),
    re.compile(r"NL\s*-\s*6709", re.I),
    re.compile(r"Uw klantnummer", re.I),
    re.compile(r"Ingenieursbureau", re.I),
    re.compile(r"T\s+monstername|T\s+klantenservice|agro@", re.I),
    re.compile(r"www\.\w", re.I),
    re.compile(r"vrijgegeven|aansprakelijk|dienstverlening", re.I),
    re.compile(r"H\.A\.C\.\s*Martin|Managing Director", re.I),
    re.compile(r"ingeschreven in het", re.I),
    re.compile(r"nader omschreven|analysemethoden\.\s*$", re.I),
    re.compile(r"Pagina:", re.I),
    re.compile(r"Totaal aantal pagi", re.I),
    re.compile(r"Rapportidentificatie", re.I),
    re.compile(r"^\s*\d{6}/\d{9}", re.I),                        # "796658/006856247"
    re.compile(r"Onderzoek\s+Onderzoek|Onderzoek-/ordernr", re.I),
    re.compile(r"Datum monstername", re.I),
    re.compile(r"^\s*\d{5}\s+\w+", re.I),                        # "79271 Merwedekanaal"
    re.compile(r"Methode\s+Resultaat\s+Eenheid", re.I),          # Column headers
    re.compile(r"Eenheid\s+Resultaat\s+Streef", re.I),
    re.compile(r"Resultaat\b.*Streef", re.I),
    re.compile(r"laag\s+vrij laag\s+goed", re.I),
    re.compile(r"Streeftraject\b", re.I),
    re.compile(r"^\s*Chemisch\s*$", re.I),
    re.compile(r"^\s*Fysisch\s*$", re.I),
    re.compile(r"^\s*Biologisch\s*$", re.I),
    re.compile(r"Bemestingsadviezen", re.I),
    re.compile(r"Het resultaat wordt", re.I),
    re.compile(r"Dit is geen beoordeling", re.I),
    re.compile(r"Advies\b.*Gewas:", re.I),
    re.compile(r"Er is door u", re.I),
    re.compile(r"Toelichting\b", re.I),
    re.compile(r"Het berekende\b", re.I),
    re.compile(r"K-getal\b", re.I),
    re.compile(r"Fosfaat:\s*$|Kali:\s*$|Bodemleven:\s*$", re.I),
    re.compile(r"kengetallen|adviesberekening|onderzoeksprojecten", re.I),
    re.compile(r"biologische\s+bodemvruchtbaarheid", re.I),
    re.compile(r"waardering\s+gegeven|hoeveelheid\s+organische", re.I),
    re.compile(r"meer informatie beschikbaar", re.I),
    re.compile(r"Contact\s*&\s*info", re.I),
    re.compile(r"Bemonsterde laag", re.I),
    re.compile(r"Grondsoort\b", re.I),
    re.compile(r"Monster genomen door", re.I),
    re.compile(r"Contactpersoon monstername", re.I),
    re.compile(r"Na verzending|Een heranalyse", re.I),
    re.compile(r"Indien de volgende|invloed zijn op", re.I),
    re.compile(r"gewas,\s*teelttype|Dit geldt ook voor", re.I),
    re.compile(r"De op pagina", re.I),
    re.compile(r"De resultaten\b", re.I),
    re.compile(r"Alle verrichtingen", re.I),
    re.compile(r"Het monster is", re.I),
    re.compile(r"De start van", re.I),
    re.compile(r"vinden op www|meetonzekerheid", re.I),
    re.compile(r"Q\s+Methode geaccrediteerd", re.I),
    re.compile(r"Em:\s+Eigen methode", re.I),
    re.compile(r"ind\)\s+Resultaat", re.I),
    re.compile(r"specificaties.*analysemethoden", re.I),
    # Korrelgrootte header / decoration (data handled by _extract_korrelgrootte)
    re.compile(r"^\s*Korrelgrootte\s+Eenheid", re.I),
    re.compile(r"^\s*weergegeven\s+in\b", re.I),
    re.compile(r"^\s*de\s+minerale\s*$", re.I),
    re.compile(r"^\s*delen\b", re.I),
    re.compile(r"^\s*\(granulair\)", re.I),
    re.compile(r"^\d+-\d+\s*[µu]m\b"),                           # Korrelgrootte data line
    re.compile(r"M50\s+Mediaan", re.I),
    re.compile(r"D60/D10\b", re.I),
]


def _should_skip(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if _HA_UNIT_RE.search(stripped):
        return True
    return any(p.search(stripped) for p in _SKIP_PATTERNS)


# ── Line Parser ──────────────────────────────────────────────────────────

def _parse_line(line: str) -> dict | None:
    """
    Parse a standalone BW data row.

    Format A (lab-results page — value BEFORE unit):
      "Analyse   N-totale bodemvoorraad   3650   mg N/kg   Em: NIRS   Q"
      Strategy: find unit, value is the last numeric token in text before unit.

    Format B (summary page — value AFTER unit):
      "               Klei (<2 µm)      %                   26"
      Strategy: find unit, value is the first numeric token after unit.
    """
    stripped = line.strip()
    if not stripped:
        return None

    # --- Locate the best (longest, rightmost) unit match ---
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

    # --- No known unit: may be unitless pH ---
    if best_match is None:
        em_match = re.search(r"\s+(Em:|PAL\d|Cf:|PHC)", stripped)
        if not em_match:
            return None
        left = stripped[:em_match.start()].strip()
        return _try_format_a(left, "")

    unit = best_match.group(1)
    left = stripped[:best_match.start()].strip()
    right = stripped[best_match.end():].strip()

    # Remove "ind)" marker
    left = re.sub(r"\s+ind\)\s*", " ", left)

    # --- Try Format A (value in left, before the unit) ---
    result = _try_format_a(left, unit)
    if result is not None:
        return result

    # --- Fall back to Format B (value in right, after the unit) ---
    return _try_format_b(left, unit, right)


def _try_format_a(left: str, unit: str) -> dict | None:
    """Value is the last whitespace-separated token of *left*."""
    parts = re.split(r"\s{2,}", left)
    if len(parts) < 2:
        return None
    last = parts[-1].strip()
    if not re.match(r"^[<>]?\s*\d+(?:[.,]\d+)?$", last):
        return None

    value = _normalise_value(last)
    param_text = " ".join(parts[:-1])
    param_text = re.sub(r"^(?:Analyse|resultaten)\s+", "", param_text, flags=re.I)
    param = param_text.strip()
    if not param:
        return None
    return {"parameter": param, "value": value, "unit": unit}


def _try_format_b(left: str, unit: str, right: str) -> dict | None:
    """Value is the first numeric token of *right*."""
    if not right:
        return None
    val_m = re.match(r"^\s*(<\s*)?([\d]+(?:[.,]\d+)?)", right)
    if not val_m:
        return None

    raw_val = (val_m.group(1) or "") + val_m.group(2)
    value = _normalise_value(raw_val)

    parts = re.split(r"\s{2,}", left)
    param_text = " ".join(parts)
    param_text = re.sub(r"^(?:Analyse|resultaten)\s+", "", param_text, flags=re.I)
    param = param_text.strip()
    if not param:
        return None
    return {"parameter": param, "value": value, "unit": unit}


# ── Korrelgrootte (Grain-Size) Extraction ────────────────────────────────

# Matches "0-2 µm  %  35,1" or "1000-2000 µm  %  < 0,1" (two-column safe)
_KORREL_RE = re.compile(r"(\d+-\d+)\s*[µu]m\s+%\s+(<\s*)?(\d+(?:[.,]\d+)?)")

# M50 Mediaan and D60/D10 ratio (on the same korrelgrootte page)
_M50_RE = re.compile(r"M50\s+Mediaan\s+[µu]m\s+(\d+(?:[.,]\d+)?)")
_D60D10_RE = re.compile(r"D60/D10\s+ratio\s+(\d+(?:[.,]\d+)?)")


def _extract_korrelgrootte(pages: List[str], sample_id: str) -> List[dict]:
    """
    Extract grain-size fractions from the korrelgrootte table.

    BemestingsWijzer reports *differential* fractions on mineral-fraction
    basis (e.g. "0-2 µm  35.1%", "2-16 µm  18.4%").  The matcher's alias
    system expects *cumulative* thresholds ("Korrelgrootte < 2 µm", etc.),
    so we convert here by running-sum over sorted bins.

    Output unit "% min. delen" signals MD basis to the matcher, which
    reroutes to the _md cumulative series automatically.

    Also extracts M50 Mediaan and D60/D10 ratio when present.
    """
    rows: List[dict] = []
    diff_fracs: dict[int, float] = {}     # upper_boundary_µm → value

    for page in pages:
        lower_text = page.lower()
        if "granulair" not in lower_text and "korrelgrootte" not in lower_text:
            continue

        # ── Differential fractions ──
        for m in _KORREL_RE.finditer(page):
            range_str = m.group(1)                       # e.g. "0-2"
            _lo_str, hi_str = range_str.split("-")
            hi = int(hi_str)
            raw_val = (m.group(2) or "") + m.group(3)
            val_str = _normalise_value(raw_val)
            try:
                val = float(val_str.lstrip("<>"))
            except ValueError:
                continue
            diff_fracs[hi] = val

        # ── M50 Mediaan ──
        m50 = _M50_RE.search(page)
        if m50:
            rows.append({
                "sample_id": sample_id,
                "parameter": "M50",
                "value": _normalise_value(m50.group(1)),
                "unit": "µm",
            })

        # ── D60/D10 ratio ──
        d60 = _D60D10_RE.search(page)
        if d60:
            rows.append({
                "sample_id": sample_id,
                "parameter": "D60/D10",
                "value": _normalise_value(d60.group(1)),
                "unit": "",
            })

    if not diff_fracs:
        return rows

    # ── Convert differential → cumulative ──
    cumulative = 0.0
    for threshold in sorted(diff_fracs):
        cumulative += diff_fracs[threshold]
        rows.append({
            "sample_id": sample_id,
            "parameter": f"Korrelgrootte < {threshold} µm",
            "value": str(round(cumulative, 2)),
            "unit": "% min. delen",
        })

    return rows


# ── Targeted Slib Extraction ─────────────────────────────────────────────

_SLIB_RE = re.compile(
    r"[Ss]lib\s*\(<?\s*16\s*[µu]m\).*?%\s+(\d+(?:[.,]\d+)?)",
    re.IGNORECASE | re.DOTALL,
)

# N-leverend vermogen: the one per-hectare value that is scored (Agro
# calculates it). Printed on the advisory page, which is not a data page.
_N_LEVEREND_RE = re.compile(
    r"^(N-leverend vermogen)\s+(kg N/ha)\s+([<>]?\s*\d+(?:[.,]\d+)?)\b", re.IGNORECASE
)


# ── Main Parser ──────────────────────────────────────────────────────────

def parse_bemestingswijzer_standalone(pages: List[str]) -> pd.DataFrame:
    """
    Parse a standalone BemestingsWijzer report.

    Parameters
    ----------
    pages : list[str]
        Page texts (sort=True extraction).

    Returns
    -------
    pd.DataFrame
        Long-format: sample_id, parameter, value, unit
    """
    sample_id = _find_sample_name(pages)
    if not sample_id:
        print("      ⚠️  BW standalone parser: no sample name found")
        return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    print(f"      Found sample: {sample_id}")

    rows: List[dict] = []

    # ── Parse data pages (Format A + Format B lines) ─────────────────────
    for page in pages:
        if not _is_data_page(page):
            continue
        for line in page.split("\n"):
            if _should_skip(line):
                continue
            parsed = _parse_line(line)
            if parsed is None:
                continue
            rows.append({
                "sample_id": sample_id,
                "parameter": parsed["parameter"],
                "value": parsed["value"],
                "unit": parsed["unit"],
            })

    # ── Targeted Slib extraction (robust against line-split rendering) ───
    for page in pages:
        if not _is_data_page(page):
            continue
        m = _SLIB_RE.search(page)
        if m:
            rows.append({
                "sample_id": sample_id,
                "parameter": "Slib (<16 µm)",
                "value": _normalise_value(m.group(1)),
                "unit": "%",
            })

    # ── Targeted N-leverend vermogen (any page; one sample per report) ────
    for page in pages:
        for line in page.split("\n"):
            m = _N_LEVEREND_RE.match(line.strip())
            if m:
                rows.append({
                    "sample_id": sample_id,
                    "parameter": m.group(1),
                    "value": _normalise_value(m.group(3)),
                    "unit": m.group(2),
                })

    # ── Korrelgrootte fractions ──────────────────────────────────────────
    rows.extend(_extract_korrelgrootte(pages, sample_id))

    df = pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit"])

    # Dedup: keep last occurrence (lab-results page value over summary)
    df = df.drop_duplicates(subset=["sample_id", "parameter", "unit"], keep="last")
    df = df.reset_index(drop=True)

    print(f"      Extracted {len(df)} rows from BW standalone parser")
    return df
