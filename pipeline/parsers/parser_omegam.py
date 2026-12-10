"""
parser_omegam.py
----------------
Deterministic parser for Eurofins Omegam lab reports.

Format characteristics:
  - Multi-sample columnar matrix (2–5 samples per page)
  - With sort=True, PyMuPDF returns each data row as ONE line:
      "Q  droge stof            %                  38,0                 54,2                 36,8"
  - Accreditation flag (Q/S) at start, then parameter, unit, values
  - Sample IDs from mapping block: "8724703 = ALE5_HW_MV100_S (84-120)"
  - Section headers: "Algemeen onderzoek - fysisch", "Fracties t.o.v. ..."
  - Dutch comma decimals: "38,0" means 38.0
  - Detection limits: "< 0,1"
"""

import re
from typing import List

import pandas as pd


# ── Sample ID Detection ──────────────────────────────────────────────────

_MONSTERREF_RE = re.compile(
    r"(\d{7,})\s*=\s*(.+)",  # "8724703 = ALE5_HW_MV100_S (84-120)"
)

_MONSTERCODE_LINE_RE = re.compile(
    r"Monstercode\s*:\s*(.+)", re.IGNORECASE
)


def _extract_sample_ids(pages: List[str]) -> List[str]:
    """
    Find sample IDs from the Omegam certificate pages.

    Tries two patterns:
      1. "8724703 = description" reference lines
      2. "Monstercode : 8724703  8724704  8724705" header line
    """
    sample_ids = []

    for page in pages:
        for code, _desc in _MONSTERREF_RE.findall(page):
            if code not in sample_ids:
                sample_ids.append(code)

    if sample_ids:
        return sample_ids

    # Fallback: Monstercode line
    for page in pages:
        m = _MONSTERCODE_LINE_RE.search(page)
        if m:
            codes = re.findall(r"\d{7,}", m.group(1))
            for c in codes:
                if c not in sample_ids:
                    sample_ids.append(c)

    return sample_ids


def _get_page_sample_ids(page_text: str, all_sample_ids: List[str]) -> List[str]:
    """Get the sample IDs present on this specific page."""
    m = _MONSTERCODE_LINE_RE.search(page_text)
    if m:
        codes = re.findall(r"\d{7,}", m.group(1))
        if codes:
            return codes
    return all_sample_ids


# ── Value Parsing ────────────────────────────────────────────────────────

# Known unit patterns (lowercase, longest first for greedy matching)
_KNOWN_UNITS = [
    "% (m/m ds)", "% (m/m md)", "% (m/m)", "%",
    "g/kg ds", "g/kg", "mg/kg ds", "mg/kg",
    "µg/kg ds", "µg/kg", "ug/kg ds", "ug/kg",
    "mmol+/kg", "mmol ca/l", "mmol/kg",
    "mg n/kg", "mg p/kg", "mg k/kg", "mg s/kg",
    "mg mg/kg", "mg ca/kg", "mg na/kg", "mg al/kg",
    "mg p2o5/100 g", "mg p/100 g",
    "kg/m3", "mm", "µm", "um", "°c", "ph",
]

# Build regex: match any known unit (longest first)
_UNIT_RE = re.compile(
    r"(" + "|".join(
        re.escape(u) for u in sorted(_KNOWN_UNITS, key=len, reverse=True)
    ) + r")",
    re.IGNORECASE,
)


def _normalise_value(text: str) -> str:
    """Normalise Dutch value: comma → dot, strip whitespace around <>."""
    v = text.strip()
    v = re.sub(r"<\s+", "<", v)
    v = re.sub(r">\s+", ">", v)
    v = v.replace(",", ".")
    return v


# ── Line Classification ─────────────────────────────────────────────────

_SKIP_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"^\s*\d+\s*/\s*\d+\s*$"),                    # "2 / 7"
    re.compile(r"A\s*N\s*A\s*L\s*Y\s*S\s*E", re.I),
    re.compile(r"projectcode\s*:", re.I),
    re.compile(r"uw project", re.I),
    re.compile(r"opdrachtgever", re.I),
    re.compile(r"uw monsterreferenties", re.I),
    re.compile(r"^\d{7,}\s*=\s*", re.I),                     # sample ref line
    re.compile(r"opgegeven bemonsteringsdatum", re.I),
    re.compile(r"ontvangstdatum", re.I),
    re.compile(r"startdatum", re.I),
    re.compile(r"monstercode\s*:", re.I),
    re.compile(r"uw matrix", re.I),
    re.compile(r"algemeen onderzoek", re.I),
    re.compile(r"fracties t\.o\.v\.", re.I),
    re.compile(r"dit analyse-certificaat", re.I),
    re.compile(r"de met een", re.I),
    re.compile(r"opdrachtverificatiecode", re.I),
    re.compile(r"eurofins", re.I),
    re.compile(r"kvk|iban|btw|www\.", re.I),
    re.compile(r"ref\.\s*:", re.I),
]


def _should_skip_line(line: str) -> bool:
    return any(p.search(line) for p in _SKIP_PATTERNS)


# ── Data Row Parser ──────────────────────────────────────────────────────

def _parse_data_row(line: str, n_samples: int) -> dict | None:
    """
    Parse a single data row from the horizontal layout.

    Line format: "[Q|S]  parameter_name   unit   val1   val2   val3"
    Example: "Q  droge stof            %                  38,0                 54,2                 36,8"
    Example: "Q  puin > 2 mm           % (m/m ds)       < 0,1              < 0,1              < 0,1"

    Returns dict with 'parameter', 'unit', 'values' or None.
    """
    stripped = line.strip()
    if not stripped:
        return None

    # Find all unit matches in the line — pick the one that is:
    # 1. Preceded by whitespace (not embedded in a word)
    # 2. Longest match (most specific unit)
    # 3. If tied, furthest right (closest to the values)
    best_match = None
    best_len = 0

    for m in _UNIT_RE.finditer(stripped):
        pos = m.start()
        # Unit must be preceded by whitespace (not embedded in a word)
        if pos > 0 and not stripped[pos - 1].isspace():
            continue
        # Prefer longer matches, then rightmost position
        if len(m.group()) > best_len or (len(m.group()) == best_len and
                                          (best_match is None or pos > best_match.start())):
            best_match = m
            best_len = len(m.group())

    if best_match:
        unit = best_match.group(1)
        left = stripped[:best_match.start()].strip()
        right = stripped[best_match.end():].strip()
    else:
        # No unit found — might be unitless (e.g., grondsoortcode)
        parts = re.split(r"\s{4,}", stripped, maxsplit=1)
        if len(parts) < 2:
            return None
        left = parts[0]
        right = parts[1]
        unit = ""

    # Strip accreditation flag from left side
    accred_match = re.match(r"^([QSA])\s+", left, re.IGNORECASE)
    if accred_match:
        param = left[accred_match.end():].strip()
    else:
        param = left.strip()

    if not param:
        return None

    # Extract values: match "< 0,1" or "38,0" or "44" etc.
    value_tokens = re.findall(r"<\s*\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?", right)

    if not value_tokens:
        return None

    values = [_normalise_value(v) for v in value_tokens]

    # Accept if value count matches sample count
    if len(values) != n_samples:
        return None

    return {
        "parameter": param,
        "unit": unit,
        "values": values,
    }


# ── Merge-layer metadata extraction ─────────────────────────────────────
#
# Build a map from Omegam monsternummer → location reference so the
# sample_merger can extract the MV-number for Case C matching.

def _build_monsterreferentie_map(pages: List[str]) -> dict[str, str]:
    """Return {monsternummer: location_ref} from 'NNNNN = ALE5_OW_MV34_S …' lines."""
    ref_map: dict[str, str] = {}
    for page in pages:
        for code, desc in _MONSTERREF_RE.findall(page):
            ref_map[code.strip()] = desc.strip()
    return ref_map


def _emit_monsterreferentie_rows(
    sample_ids: list[str], ref_map: dict[str, str]
) -> list[dict]:
    """Emit one __meta_monsterreferentie row per sample that has a location ref."""
    meta: list[dict] = []
    for sid in sample_ids:
        ref = ref_map.get(sid)
        if ref:
            meta.append({"sample_id": sid, "parameter": "__meta_monsterreferentie",
                          "value": ref, "unit": ""})
    return meta


# ── Main Parser ──────────────────────────────────────────────────────────

def parse_omegam(pages: List[str]) -> pd.DataFrame:
    """
    Parse an Omegam lab report from page texts.

    Parameters
    ----------
    pages : list[str]
        Page texts (already filtered to data pages only).

    Returns
    -------
    pd.DataFrame
        Long-format: sample_id, parameter, value, unit
    """
    # 1. Find all sample IDs across all pages
    all_sample_ids = _extract_sample_ids(pages)
    if not all_sample_ids:
        print("      ⚠️  Omegam parser: no sample IDs found")
        return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    print(f"      Found {len(all_sample_ids)} samples: {all_sample_ids}")
    ref_map = _build_monsterreferentie_map(pages)

    # 2. Parse each data page
    rows = []

    for page_text in pages:
        # Determine sample IDs on this specific page
        page_samples = _get_page_sample_ids(page_text, all_sample_ids)
        n_samples = len(page_samples)

        if n_samples == 0:
            continue

        for line in page_text.split("\n"):
            if _should_skip_line(line):
                continue

            parsed = _parse_data_row(line, n_samples)
            if parsed is None:
                continue

            for j, val in enumerate(parsed["values"]):
                if j < len(page_samples):
                    rows.append({
                        "sample_id": page_samples[j],
                        "parameter": parsed["parameter"],
                        "value": val,
                        "unit": parsed["unit"],
                    })

    rows.extend(_emit_monsterreferentie_rows(all_sample_ids, ref_map))

    df = pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit"])
    print(f"      Extracted {len(df)} rows from Omegam parser")
    return df


def parse_omegam_with_bw(pages: List[str], ref_pages: List[str] | None = None) -> pd.DataFrame:
    """
    Parse an Omegam envelope that contains BemestingsWijzer bijlagen (Case C).

    The Omegam envelope has reference lines mapping BW monsternummers to location
    strings (e.g. "8712674 = ALE5_OW__MV65_S (65-102)").  The BW nutrient data
    lives on the bijlage pages in BW key-value format.

    Steps:
      1. Build {BW_monsternr → location_ref} from the Omegam reference lines.
      2. Run the BemestingsWijzer parser on all pages to get BW nutrient rows.
      3. Emit __meta_monsterreferentie for each BW sample that appears in the
         ref_map so the Case C key extractor can find the MV number.

    `ref_pages` are the pages searched for the reference lines (default: `pages`).
    The caller passes every page of the PDF: the reference list sits on a cover
    page that both the default page selection and filter_non_data_pages drop, and
    without it no BW sample gets a merge key. Monsternummers are 7+ digit lab
    codes, so reading them from the whole PDF cannot attach a wrong reference.

    Returns
    -------
    pd.DataFrame
        BW supplement rows (columns: sample_id, parameter, value, unit).
        source_format is set to "bemestingswijzer" by the caller.
    """
    from pipeline.parsers.parser_bemestingswijzer import parse_bemestingswijzer

    ref_map = _build_monsterreferentie_map(ref_pages if ref_pages is not None else pages)

    bw_df = parse_bemestingswijzer(pages)
    if bw_df is None or bw_df.empty:
        print("      ⚠️  Omegam-with-BW: BW parser found no data on bijlage pages")
        return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    # Collect the BW sample IDs (always strings for ref_map lookup)
    bw_sample_ids = [str(s) for s in bw_df["sample_id"].unique().tolist()]
    meta_rows = _emit_monsterreferentie_rows(bw_sample_ids, ref_map)

    if not meta_rows:
        print("      ⚠️  Omegam-with-BW: no location refs found for BW samples — "
              "Case C matching will fall back to orphan handling")

    if meta_rows:
        meta_df = pd.DataFrame(meta_rows, columns=["sample_id", "parameter", "value", "unit"])
        result = pd.concat([bw_df, meta_df], ignore_index=True)
    else:
        result = bw_df.copy()

    print(f"      Omegam-with-BW: {len(bw_df)} BW rows + {len(meta_rows)} meta rows "
          f"for {len(bw_sample_ids)} samples")
    return result
