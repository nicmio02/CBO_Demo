"""
parser_analytico_old.py
-----------------------
Deterministic, position-based parser for Eurofins Analytico old-format lab reports.

Handles:
  - Multi-sample columnar matrix (4-5 samples)
  - Sparse columns: not every parameter has values for every sample
  - Footnote markers (1), 2), etc.) on separate lines or inline
  - PFAS parameters with µg/kg ds unit and long names
  - Unitless rows (Zuurgraad/pH, Meettemperatuur)
  - Multi-line parameter names (wrapped PFAS names)
  - "Zie bijl." entries → skipped
  - Chromatogram references → skipped
  - Som-parameter rows with footnote markers
"""

import re
from typing import List, Optional

import pandas as pd


# ── Sample ID Detection ──────────────────────────────────────────────────

_SAMPLE_MAP_RE = re.compile(
    r"^(\d+)\s+(\S+.*?)\s{2,}(?:Waterbodem|Grond|Bodem|Sediment)",
    re.MULTILINE,
)

# Fallback mapping-table pattern for a template variant where the trailing
# "Waterbodem/Grond/..." matrix-column value gets detached from the "<nr>
# <name>" row onto its own text block (extracted well after the numbered
# rows, e.g. after the page footer) — breaking _SAMPLE_MAP_RE's same-line
# requirement. Anchored on the table header, then read row by row until the
# numbered block ends.
_SAMPLE_MAP_HEADER_RE = re.compile(r"Nr\.\s+Uw monsteromschrijving", re.IGNORECASE)
_SAMPLE_MAP_FALLBACK_LINE_RE = re.compile(r"^(\d+)\s+(\S+)")

# Digits must be adjacent on the same physical line as "Eenheid" — using
# \s+ here (which matches newlines) let this drift onto an unrelated digit
# on the next line (e.g. capturing "27" from a wrapped "27-Jun-2025" date)
# for templates where the column-number guide isn't on this line at all.
_COLUMN_HEADER_RE = re.compile(
    r"Analyse[ \t]+Eenheid[ \t]+((?:\d+[ \t]*)+)",
    re.IGNORECASE,
)

# Some templates render the column-number guide ("1 2 3 4 5", or just "6" on
# a page continuing a split column-block) as its own standalone line near the
# top of the page — disconnected in the extracted text from "Analyse
# Eenheid", which is instead followed by unrelated metadata (dates, cert
# number) before the data rows begin. Only scanned as a fallback, and only
# in the first few lines, to avoid matching unrelated digit lines further
# down the page.
_TOP_DIGIT_ROW_RE = re.compile(r"^[ \t]*(\d+(?:[ \t]+\d+)*)[ \t]*$")


def _extract_sample_mapping(pages: List[str]) -> list[str]:
    """Extract ordered sample names from the bottom-of-page mapping table."""
    sample_map = {}
    for page in pages:
        for m in _SAMPLE_MAP_RE.finditer(page):
            nr = int(m.group(1))
            # Take only the first whitespace-delimited token as the sample name.
            # Group 2 may contain a long description with depth ranges or
            # sub-sample qualifiers; only the leading code (e.g. "MV85",
            # "MV01", "M03") is used as the identifier.
            full_name = m.group(2).strip()
            name = full_name.split()[0] if full_name else full_name
            sample_map.setdefault(nr, name)

    if not sample_map:
        sample_map = _extract_sample_mapping_fallback(pages)

    if sample_map:
        return [sample_map[k] for k in sorted(sample_map.keys())]
    return []


def _extract_sample_mapping_fallback(pages: List[str]) -> dict[int, str]:
    """
    Fallback sample-name extraction for the split-header template variant
    (see _SAMPLE_MAP_HEADER_RE above). Reads the "Nr / Uw monsteromschrijving"
    block directly: each row is "<nr> <name>", stopping at the first line
    that no longer matches once the numbered rows have started.
    """
    sample_map: dict[int, str] = {}
    for page in pages:
        header_m = _SAMPLE_MAP_HEADER_RE.search(page)
        if not header_m:
            continue
        block = page[header_m.end():]
        started = False
        for line in block.split("\n"):
            m = _SAMPLE_MAP_FALLBACK_LINE_RE.match(line.strip())
            if not m:
                if started:
                    break
                continue
            started = True
            nr = int(m.group(1))
            name = m.group(2)
            sample_map.setdefault(nr, name)
    return sample_map


def _detect_page_columns(page_text: str) -> Optional[List[int]]:
    """
    Detect the 1-based sample-column numbers shown on this page.

    Certificates with more samples than fit in one table width split the
    columns across multiple blocks (e.g. "1 2 3 4 5" on some pages, "6" on
    others) rather than repeating a single 1..n header throughout. Tries the
    standard "Analyse Eenheid <digits>" header first, then falls back to a
    standalone digit-only line near the top of the page for templates where
    that guide is rendered separately from "Analyse Eenheid" (see
    _TOP_DIGIT_ROW_RE above).
    """
    m = _COLUMN_HEADER_RE.search(page_text)
    if m:
        return [int(n) for n in re.findall(r"\d+", m.group(1))]

    for line in page_text.split("\n")[:8]:
        dm = _TOP_DIGIT_ROW_RE.match(line)
        if dm:
            nums = [int(n) for n in dm.group(1).split()]
            if nums:
                return nums
    return None


def _detect_n_samples(pages: List[str]) -> int:
    """
    Detect the total number of sample columns across the whole document.

    Wide certs split columns across page blocks (e.g. "1 2 3 4 5" then "6"),
    so this takes the max column number seen anywhere rather than the count
    on the first matching page.
    """
    max_n = 0
    for page in pages:
        cols = _detect_page_columns(page)
        if cols:
            max_n = max(max_n, max(cols))
    return max_n


# ── Column Position Detection ────────────────────────────────────────────

def _detect_column_positions(page_text: str, n_samples: int) -> Optional[List[int]]:
    """
    Detect the character positions of each sample column from the header line.
    Returns list of column center positions (character index of the column number
    in the header).
    """
    header_re = re.compile(r"^\s*Analyse\s+Eenheid\s+(.*)", re.MULTILINE)
    m = header_re.search(page_text)
    if m:
        line = m.group(0)
        # Find positions of column number markers (1, 2, ..., n_samples)
        # Collect all standalone single-digit matches from the header line.
        # We take the LAST n_samples matches rather than requiring an exact count,
        # because PyMuPDF may interleave footer digits (barcode numbers, page
        # indicators) with the header on pages 1-2, causing the strict equality
        # check to fail and silently skip the entire page.
        all_col_candidates = []
        for cm in re.finditer(r"(?<!\S)(\d)(?!\S)", line):
            col_num = int(cm.group(1))
            if col_num >= 1:  # Accept any column number (split-page PDFs may start at 6, not 1)
                all_col_candidates.append((col_num, cm.start()))

        # Deduplicate: if the same column number appears multiple times, keep the
        # rightmost occurrence (closest to where values actually are).
        seen = {}
        for col_num, pos in all_col_candidates:
            seen[col_num] = pos  # last occurrence wins
        col_centers = [(col_num, pos) for col_num, pos in seen.items()]

        if len(col_centers) == n_samples:
            col_centers.sort(key=lambda x: x[0])
            return [center for _, center in col_centers]

    # Fallback: some templates detach the column-number guide from "Analyse
    # Eenheid" entirely (see _detect_page_columns), so its on-page position
    # doesn't align with the data table below it. Derive positions instead
    # from the first fully-populated data row on the page (one with exactly
    # n_samples values) — its value positions ARE the real column centers.
    return _detect_column_positions_from_data(page_text, n_samples)


def _detect_column_positions_from_data(page_text: str, n_samples: int) -> Optional[List[int]]:
    """Derive column x-positions from the first data row with exactly n_samples values."""
    for line in page_text.split("\n"):
        if _should_skip(line):
            continue
        unit_match = _find_unit_in_line(line)
        if not unit_match:
            continue

        values_start_pos = unit_match.end()
        value_area = line[values_start_pos:]
        positions = []
        for vm in re.finditer(r"(<\s*)?\d+\.?\d*", value_area):
            end_in_area = vm.end()
            rest = value_area[end_in_area:end_in_area + 3].lstrip()
            if rest.startswith(")"):
                continue
            num_match = re.search(r"\d", vm.group())
            if num_match is None:
                continue
            abs_num_start = values_start_pos + vm.start() + num_match.start()
            abs_val_end = values_start_pos + vm.end()
            positions.append((abs_num_start + abs_val_end) / 2)

        if len(positions) == n_samples:
            return positions
    return None


# ── Unit / Value Patterns ────────────────────────────────────────────────

_KNOWN_UNITS = [
    "% (m/m) ds", "% (m/m ds)", "% (m/m md)", "% (m/m)",
    "% m/m ds", "% min. delen", "% ds", "%",
    "mg/kg ds", "mg/kg", "µg/kg ds", "µg/kg", "ug/kg ds", "ug/kg",
    "g/kg ds", "g/kg", "µm", "um",
    "°C",
]

_UNIT_RE = re.compile(
    r"(" + "|".join(
        re.escape(u) for u in sorted(_KNOWN_UNITS, key=len, reverse=True)
    ) + r")",
    re.IGNORECASE,
)


def _normalise_value(text: str) -> str:
    v = text.strip()
    v = re.sub(r"<\s+", "<", v)
    v = re.sub(r">\s+", ">", v)
    # Strip footnote markers like "1)" "2)" at end or beginning
    v = re.sub(r"\s*\d+\)\s*$", "", v)
    v = re.sub(r"^\s*\d+\)\s*", "", v)
    return v.strip()


# ── Line Classification ─────────────────────────────────────────────────

_SKIP_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"Analysecertificaat", re.I),
    re.compile(r"Uw project", re.I),
    re.compile(r"Uw ordernummer", re.I),
    re.compile(r"Uw monsternemer", re.I),
    re.compile(r"Projectcode", re.I),
    re.compile(r"Certificaatnummer", re.I),
    re.compile(r"Startdatum|Datum einde|Rapportagedatum", re.I),
    re.compile(r"Bijlage\b", re.I),
    re.compile(r"Pagina\b", re.I),
    re.compile(r"Analyse\s+Eenheid", re.I),
    re.compile(r"Nr\.\s+Uw monsteromschrijving", re.I),
    re.compile(r"^\d+\s+\S+\s+.*(?:Waterbodem|Grond|Bodem)", re.I),
    re.compile(r"Opgegeven monstermatrix", re.I),
    re.compile(r"Monster nr\.", re.I),
    re.compile(r"Q:\s*door RvA", re.I),
    re.compile(r"[SASVW]:\s", re.I),
    re.compile(r"Eurofins", re.I),
    re.compile(r"Gildeweg|Venecoweg|BNP Paribas|IBAN|KvK|BTW", re.I),
    re.compile(r"Dit certificaat", re.I),
    re.compile(r"TESTEN", re.I),
    re.compile(r"RvA L\d+", re.I),
    re.compile(r"Zie bijl", re.I),
    re.compile(r"Chromatogram", re.I),
    re.compile(r"Akkoord", re.I),
    re.compile(r"Pr\.coörd", re.I),
    re.compile(r"^\s*VA\s*$", re.I),
    re.compile(r"Hierbij ontvangt", re.I),
    re.compile(r"Bewaren tot", re.I),
    re.compile(r"Met vriendelijke", re.I),
    re.compile(r"Technical Manager", re.I),
    re.compile(r"^\s*Ing\.\s", re.I),
    re.compile(r"Postbus\s", re.I),
    re.compile(r"^\s*T\.a\.v\.", re.I),
    re.compile(r"^\s*Datum:", re.I),
    re.compile(r"Handtekening", re.I),
    re.compile(r"Wij vertrouwen", re.I),
    re.compile(r"afdeling Verkoop", re.I),
    re.compile(r"Opmerking\s+\d", re.I),
    re.compile(r"De toetswaarde", re.I),
    re.compile(r"Toetswaarde verhoogd", re.I),
    re.compile(r"PCB \d+ kan positief", re.I),
    re.compile(r"Indicatieve waarde", re.I),
    re.compile(r"Nadere informatie", re.I),
    re.compile(r"staan vermeld", re.I),
    re.compile(r"Specificaties analyse", re.I),
    re.compile(r"Waar van toepassing", re.I),
    re.compile(r"versie\s+juni", re.I),
    re.compile(r"^\s*Analyse\s+Methode\s+Techniek", re.I),
    re.compile(r"^\s*\.\s*$"),
    re.compile(r"Barcode\s+Boornr", re.I),
    re.compile(r"^\s*\d{10}\s+MV", re.I),
    re.compile(r"type:\s+standaard", re.I),
    re.compile(r"Softwareweg|Amersfoort|Castricum", re.I),
    re.compile(r"grondmonsters worden", re.I),
    re.compile(r"datum ontvangst", re.I),
    re.compile(r"standaardbewaarperiode", re.I),
    re.compile(r"monsters verwijzen", re.I),
    re.compile(r"monsters nadien", re.I),
    re.compile(r"analyse resultaten", re.I),
    re.compile(r"beproefde object", re.I),
    re.compile(r"Methode referentie", re.I),
    re.compile(r"Eigen methode", re.I),
    re.compile(r"^\s*W\d{4}\s", re.I),  # Method code lines
    re.compile(r"alsmede een classificatie", re.I),
    re.compile(r"^\s*\+\d+\s", re.I),  # Phone numbers like +31 (0)34...
]

_SECTION_HEADERS_RE = re.compile(
    r"^\s*(Bodemkundige analyses|Metalen|Minerale olie|"
    r"Organo\s*chloor\S*|Polychloor\S*|Fenolen|Polycyclische\s+\S+|"
    r"Chloorbenzenen|PerFluor\S*|Fysisch\S*|Extern)"
    r"(?:\s*[,\s].*)?$",
    re.IGNORECASE,
)

def _is_section_header(line: str) -> bool:
    """Check if a line is a section header (not a data row)."""
    stripped = line.strip()
    if not _SECTION_HEADERS_RE.match(stripped):
        return False
    # If the line contains a unit, it's a data row, not a header
    if _UNIT_RE.search(stripped):
        return False
    # If the line contains numeric values (measurement data), it's not a header
    if re.search(r"\d+\.\d+", stripped):
        return False
    return True

# Lines that are continuation of a multi-line parameter name
_CONTINUATION_RE = re.compile(
    r"^\s+\(N-|^\s+\(.*sulfonamid|^\s+diester\)\s*$|^\s+i\s*$|"
    r"^\s+sedimentatie\s*$|^\s+delen\)\s*$",
    re.IGNORECASE,
)

# Lines that are only footnote markers
_FOOTNOTE_ONLY_RE = re.compile(
    r"^\s*(?:\d+\)\s*)+\s*$"
)

# Method reference lines
_METHOD_REF_RE = re.compile(
    r"W\d{4}\s+(?:GC-MS|GC-FID|ICP-MS|Gravimetrie|Sedimentatie|"
    r"Laserdiffractie|Potentiometrie|Elementanalyse|Zeven|LC-MSMS)",
    re.IGNORECASE,
)

def _is_data_page(page_text: str) -> bool:
    """Check if a page contains data (has the Analyse/Eenheid header)."""
    return bool(re.search(r"Analyse\s+Eenheid\s+\d", page_text))


def _should_skip(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if _is_section_header(line):
        return True
    if _CONTINUATION_RE.match(line):
        return True
    if _FOOTNOTE_ONLY_RE.match(stripped):
        return True
    if _METHOD_REF_RE.search(stripped):
        return True
    return any(p.search(stripped) for p in _SKIP_PATTERNS)


# ── Position-Based Data Row Parser ───────────────────────────────────────

def _find_unit_in_line(line: str) -> Optional[re.Match]:
    """Find the best (longest, rightmost) unit match in the line."""
    best_match = None
    best_len = 0

    for m in _UNIT_RE.finditer(line):
        pos = m.start()
        # Unit must be preceded by whitespace (not part of param name)
        if pos > 0 and not line[pos - 1].isspace():
            continue
        # Unit should be in the unit area (roughly chars 40-80), not in the value area
        if pos > 100:
            continue
        if len(m.group()) > best_len or (len(m.group()) == best_len and
                                          (best_match is None or pos > best_match.start())):
            best_match = m
            best_len = len(m.group())

    return best_match


def _parse_data_row_positional(
    line: str,
    col_centers: List[int],
    n_samples: int,
) -> Optional[dict]:
    """
    Parse a data row using column center positions.
    Handles sparse rows where not all columns have values.
    """
    stripped = line.strip()
    if not stripped:
        return None

    # Find the unit in the original line
    unit_match = _find_unit_in_line(line)

    if unit_match:
        unit = unit_match.group(1)
        # Parameter is everything to the left of the unit
        left = line[:unit_match.start()].strip()
        values_start_pos = unit_match.end()
    else:
        # No unit found — try unitless (e.g., Zuurgraad/pH)
        unit = ""
        # For unitless rows, we need to find where parameter ends and values begin
        # Look for the first value token preceded by large whitespace
        param_val_split = re.match(
            r"^([SQA]\s{2,})?(.*?)\s{3,}(\S.*)", stripped
        )
        if not param_val_split:
            return None
        left = (param_val_split.group(1) or "") + param_val_split.group(2)
        left = left.strip()
        # Find position in original line where values start
        val_text = param_val_split.group(3)
        val_pos_in_stripped = stripped.index(val_text)
        values_start_pos = len(line) - len(line.lstrip()) + val_pos_in_stripped

    # Strip accreditation flag from left
    accred_match = re.match(r"^([SQA])\s{2,}", left, re.IGNORECASE)
    if accred_match:
        param = left[accred_match.end():].strip()
    else:
        param = left.strip()

    # Clean double spaces
    param = re.sub(r"\s{2,}", " ", param)

    if not param:
        return None

    # Skip if param looks like a page artifact
    if re.match(r"^\d+$", param):  # Just a number
        return None
    if len(param) < 2:
        return None

    # Extract values using positional approach
    values = {}
    value_area = line[values_start_pos:]
    
    # Find value tokens: optional '<' directly followed by digits
    # Use a pattern that captures the actual value position (not leading whitespace)
    for vm in re.finditer(r"(<\s*)?\d+\.?\d*", value_area):
        val_text = _normalise_value(vm.group())
        if not val_text:
            continue
        
        # Check it's not a footnote marker: digit followed by ")"
        end_in_area = vm.end()
        rest = value_area[end_in_area:end_in_area + 3].lstrip()
        if rest.startswith(")"):
            continue
        
        # For position calculation, use the start of the actual number part
        # (skip leading '<' and whitespace for positioning)
        num_match = re.search(r"\d", vm.group())
        if num_match is None:
            continue
        num_offset = num_match.start()
        
        # Absolute position of the number in the original line
        abs_num_start = values_start_pos + vm.start() + num_offset
        abs_val_end = values_start_pos + vm.end()
        val_center = (abs_num_start + abs_val_end) / 2

        # Rank all columns by distance and assign to the nearest unfilled one.
        # This prevents two identical values (e.g. two columns both reading "97")
        # from collapsing into the same column when the first match is already
        # filled — without needing a distance ceiling that risks dropping
        # legitimate values whose centers fall slightly off-column.
        col_distances = sorted(
            enumerate(col_centers),
            key=lambda x: abs(val_center - x[1]),
        )
        for col_idx, col_center in col_distances:
            if col_idx not in values:
                values[col_idx] = val_text
                break

    if not values:
        return None

    return {
        "parameter": param,
        "unit": unit,
        "values": values,
    }


# ── Main Parser ──────────────────────────────────────────────────────────

def parse_analytico_old(pages: List[str]) -> pd.DataFrame:
    """
    Parse an Analytico old-format lab report from page texts.

    Parameters
    ----------
    pages : list[str]
        Page texts (already split by form feed).

    Returns
    -------
    pd.DataFrame
        Long-format: sample_id, parameter, value, unit
    """
    # 1. Find sample mapping
    sample_ids = _extract_sample_mapping(pages)
    n_samples = len(sample_ids)

    if n_samples == 0:
        n_samples = _detect_n_samples(pages)
        if n_samples > 0:
            sample_ids = [str(i + 1) for i in range(n_samples)]
            print(f"      No sample names found, using column numbers: {sample_ids}")
        else:
            print("      ⚠️  Analytico parser: no samples detected")
            return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    print(f"      Found {n_samples} samples: {sample_ids}")

    # 2. Parse data rows using positional approach
    # Wide certs split sample columns across page blocks (e.g. "1 2 3 4 5"
    # then "6") rather than repeating a single 1..n header throughout — track
    # the active column block per page rather than assuming every page shows
    # the full 1..n_samples range.
    rows = []
    current_columns = list(range(1, n_samples + 1))

    for page in pages:
        if not _is_data_page(page):
            continue

        page_columns = _detect_page_columns(page)
        if page_columns:
            current_columns = page_columns

        col_centers = _detect_column_positions(page, len(current_columns))
        if col_centers is None:
            continue

        for line in page.split("\n"):
            if _should_skip(line):
                continue

            parsed = _parse_data_row_positional(line, col_centers, len(current_columns))
            if parsed is None:
                continue

            for col_idx, val in parsed["values"].items():
                if col_idx >= len(current_columns):
                    continue
                sample_idx = current_columns[col_idx] - 1
                if sample_idx < len(sample_ids):
                    rows.append({
                        "sample_id": sample_ids[sample_idx],
                        "parameter": parsed["parameter"],
                        "value": val,
                        "unit": parsed["unit"],
                    })

    df = pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit"])

    # Post-process parameter names
    _PARAM_FIXUPS = {
        "8:2 diPAP (8:2 Fluortelomeerfosfaat": "8:2 diPAP (8:2 Fluortelomeerfosfaat diester)",
        "PFOA totaal (Perfluoroctaanzuur) 0.7*": "PFOA totaal (Perfluoroctaanzuur)",
        "Droge Stof": "Droge stof",
    }
    if not df.empty:
        df["parameter"] = df["parameter"].replace(_PARAM_FIXUPS)

    # ── Disambiguate grain-size rows by basis (DS vs MD) ─────────────────
    #
    # Eurofins Analytico reports some grain-size thresholds twice:
    #   "Korrelgrootte < 63 µm"  unit="% (m/m) ds"    → dry-soil basis
    #   "Korrelgrootte < 63 µm"  unit="% min. delen"   → mineral-fraction basis
    #
    # These have identical parameter names but fundamentally different meanings.
    # Any downstream dedup on (sample_id, parameter) — without considering
    # unit — collapses them, losing the mineral-fraction row.
    #
    # Fix: append ", laser" to grain-size parameter names that have an MD-basis
    # unit.  This disambiguates them so both rows survive any dedup path.
    # The matcher's alias map already has entries like
    # "korrelgrootte < 63 µm, laser" → "raw_cum_63um" with unit-based
    # rerouting to raw_cum_63um_md when "min. delen" is detected.
    if not df.empty:
        _MD_UNIT_INDICATORS = ("min. delen", "min delen", "minerale delen",
                               "m/m md", "% md")
        md_mask = (
            df["parameter"].str.contains(r"^Korrelgrootte\s*<\s*\d+",
                                         case=False, regex=True, na=False)
            & df["unit"].str.lower().apply(
                lambda u: any(ind in u for ind in _MD_UNIT_INDICATORS)
                if isinstance(u, str) else False
            )
            # Don't rename rows that already have a method suffix
            & ~df["parameter"].str.contains(r",\s*\w+$", regex=True, na=False)
        )
        n_renamed = md_mask.sum()
        if n_renamed:
            df.loc[md_mask, "parameter"] = (
                df.loc[md_mask, "parameter"] + ", laser"
            )
            print(f"      Disambiguated {n_renamed} grain-size rows "
                  f"(appended ', laser' to MD-basis parameter names)")

    # Deduplicate: combined PDFs bundle multiple sub-certificates that each repeat
    # shared parameters (Droge stof, Gloeirest, Organische stof). Keep the first
    # occurrence, which comes from the primary sub-certificate.
    before = len(df)
    df = df.drop_duplicates(subset=["sample_id", "parameter", "unit"], keep="first")
    df = df.reset_index(drop=True)
    n_dropped = before - len(df)
    if n_dropped:
        print(f"      Dropped {n_dropped} duplicate rows (combined PDF sub-certificates)")

    print(f"      Extracted {len(df)} rows from Analytico old parser")
    return df
