"""
parser_analytico_new.py
-----------------------
Deterministic parser for Eurofins Analytico new/PoA format lab reports.

Format characteristics (with sort=True):
  - Multi-sample columnar matrix, each data row on ONE line:
      "S0  Droge stof                    % (m/m)                    64,7              60,9              76,7              76,2"
  - Accreditation: S0, AC (two chars) — different from old format's single S/Q
  - Dutch comma decimals: "64,7" not "64.7"
  - Inline method reference lines between data rows:
      "pb. 3210-1 & NEN-EN 15934"  or  "NEN 6980"
  - Footnote markers: "3)" after detection limit values
  - Certificate numbers: "AR-421-2025-137160-01"
  - Sample mapping at bottom: "1   M01 01-01 (840-890)...   Waterbodem AS3000   12-12-2025   421-2025-00412446"
"""

import re
from typing import List

import pandas as pd


# ── Sample ID Detection ──────────────────────────────────────────────────

_SAMPLE_MAP_RE = re.compile(
    r"^(\d+)\s{2,}(\S+.*?)\s{2,}(?:Waterbodem|Grond|Bodem|Sediment)",
    re.MULTILINE,
)

_COLUMN_HEADER_RE = re.compile(
    r"Analyse\s+Eenheid\s+((?:\d+\s*)+)",
    re.IGNORECASE,
)


_LAYER_SUFFIX_RE = re.compile(r"^\(S\d+\)$")


def _extract_sample_mapping(pages: List[str]) -> list[str]:
    """Extract ordered sample names from the mapping table."""
    sample_map = {}

    for page in pages:
        for m in _SAMPLE_MAP_RE.finditer(page):
            nr = int(m.group(1))
            full_name = m.group(2).strip()
            tokens = full_name.split()
            # Preserve "MV01 (S1)" layer suffix so Case D keys include the layer.
            # For depth-range names like "M01 01-01 (840-890)" we keep only the first token.
            if len(tokens) >= 2 and _LAYER_SUFFIX_RE.match(tokens[1]):
                name = f"{tokens[0]} {tokens[1]}"
            else:
                name = tokens[0] if tokens else full_name
            sample_map[nr] = name

    if sample_map:
        return [sample_map[k] for k in sorted(sample_map.keys())]
    return []


def _detect_n_samples(pages: List[str]) -> int:
    """Detect number of sample columns from the header line."""
    for page in pages:
        m = _COLUMN_HEADER_RE.search(page)
        if m:
            nums = re.findall(r"\d+", m.group(1))
            return len(nums)
    return 0


def _detect_page_columns(page: str) -> list[int] | None:
    """
    Detect the 1-based sample-column numbers shown on this page's header.

    Certificates with more samples than fit in one table width split the
    columns across multiple blocks (e.g. "1 2 3 4 5" on some pages, "6 7 8"
    on others) rather than repeating a single 1..n header throughout.
    """
    m = _COLUMN_HEADER_RE.search(page)
    if m:
        return [int(n) for n in re.findall(r"\d+", m.group(1))]
    return None


# ── Unit / Value Patterns ────────────────────────────────────────────────

_KNOWN_UNITS = [
    "% (m/m) ds", "% (m/m ds)", "% (m/m md)", "% (m/m)",
    "% m/m ds", "% min. delen", "% ds", "%",
    "mg/kg ds", "mg/kg", "µg/kg ds", "µg/kg", "ug/kg ds", "ug/kg",
    "g/kg ds", "g/kg", "µm", "um",
]

_UNIT_RE = re.compile(
    r"(" + "|".join(
        re.escape(u) for u in sorted(_KNOWN_UNITS, key=len, reverse=True)
    ) + r")",
    re.IGNORECASE,
)

# pH is the one analysis printed without a unit ("Q  Zuurgraad (pH-CaCl2)  7.4").
# Anchored to the start of the parameter so "Meettemperatuur (pH-CaCl2)  °C"
# and the method-reference lines ("Zuurgraad (pH-CaCl2)  W0524 ...") stay out.
_UNITLESS_ROW_RE = re.compile(
    r"^((?:S0|AC|[SQA])\s+)?((?:zuurgraad|ph)\b.*?)\s{3,}(?=[<\d])", re.IGNORECASE
)


def _normalise_value(text: str) -> str:
    """Normalise Dutch comma-decimal values."""
    v = text.strip()
    v = re.sub(r"<\s+", "<", v)
    v = re.sub(r">\s+", ">", v)
    # Remove footnote markers like "3)" 
    v = re.sub(r"\s*\d+\)\s*$", "", v)
    # Comma → dot for decimals
    v = v.replace(",", ".")
    return v


# ── Line Classification ─────────────────────────────────────────────────

_SKIP_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"Certificaatnummer", re.I),
    re.compile(r"Pagina:", re.I),
    re.compile(r"Analyse\s+Eenheid", re.I),
    re.compile(r"No\.\s+Uw Monsteromschrijving", re.I),
    re.compile(r"^\d+\s{2,}\S+.*(?:Waterbodem|Grond|Bodem)", re.I),  # Sample mapping
    re.compile(r"^\s+\S+.*(?:01-\d|MV\d|\d{3}-\d{3})", re.I),  # Continuation of long sample descriptions
    re.compile(r"bemonsterings", re.I),
    re.compile(r"^\s*-\s*datum", re.I),
    re.compile(r"Dit certificaat", re.I),
    re.compile(r"Eurofins", re.I),
    re.compile(r"Gildeweg|KvK|IBAN|BTW|BNP|BIC|www\.", re.I),
    re.compile(r"Op al onze", re.I),
    re.compile(r"TESTEN|RvA", re.I),
    re.compile(r"Ons Monsternr", re.I),
    # Method reference lines (unique to PoA format)
    re.compile(r"^\s*pb[\.,]", re.I),              # "pb. 3210-1 & NEN-EN 15934"
    re.compile(r"^\s*NEN[\s-]", re.I),             # "NEN 6980", "NEN-EN-ISO..."
    re.compile(r"^\s*ISO\s", re.I),
    re.compile(r"^\s*Eigen methode", re.I),
]

_SECTION_HEADERS_RE = re.compile(
    r"^\s*(Bodemkundige analyses|Metalen|Minerale olie|"
    r"Organo\s*chloor|Polychloor|Fenolen|Polycyclische|"
    r"Chloorbenzenen|PerFluor|Fysisch|Extern)\b",
    re.IGNORECASE,
)


def _should_skip(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if _SECTION_HEADERS_RE.match(stripped):
        return True
    return any(p.search(stripped) for p in _SKIP_PATTERNS)


# ── Data Row Parser ──────────────────────────────────────────────────────

def _parse_data_row(line: str, n_samples: int) -> dict | None:
    """
    Parse: "[S0|AC]  parameter_name   unit   val1  val2  ...  valN"

    Values use Dutch comma decimals and may have footnote markers.
    """
    stripped = line.strip()
    if not stripped:
        return None

    # Find the unit — must be preceded by whitespace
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

    if best_match:
        unit = best_match.group(1)
        left = stripped[:best_match.start()].strip()
        right = stripped[best_match.end():].strip()
    else:
        unitless = _UNITLESS_ROW_RE.match(stripped)
        if not unitless:
            return None
        unit = ""
        left = stripped[:unitless.end()].strip()
        right = stripped[unitless.end():].strip()

    # Strip accreditation flag (S0, AC, S, Q, A)
    accred_match = re.match(r"^(S0|AC|[SQA])\s{1,}", left, re.IGNORECASE)
    if accred_match:
        param = left[accred_match.end():].strip()
    else:
        param = left.strip()

    if not param:
        return None

    # Extract values — Dutch comma decimals, detection limits, footnote markers
    # Match: "64,7" or "< 0,20" or "< 12" or "0,060" or "< 0,0049   3)"
    value_tokens = re.findall(
        r"<\s*\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?",
        # Strip footnote markers from right side first
        re.sub(r"\d+\)\s*", "", right)
    )

    if not value_tokens:
        return None

    values = [_normalise_value(v) for v in value_tokens]

    if len(values) != n_samples:
        return None

    return {
        "parameter": param,
        "unit": unit,
        "values": values,
    }


# ── Sparse-row positional recovery ───────────────────────────────────────
#
# _parse_data_row above requires exactly n_samples values and rejects the row
# otherwise.  That silently drops any analysis ordered for only a subset of the
# samples in a multi-sample certificate — most importantly the waterbodem laser
# grain-size series ("Korrelgrootte < X µm  % min. delen") and the coarse
# "Korrelgrootte > 2 mm" row, which labs routinely run for only 1-2 columns.
# The two helpers below recover those rows by assigning each value to the
# nearest sample column using character offsets (requires layout-preserved
# text — see process_generic_report's pdftotext -layout re-extraction).

def _detect_page_column_positions(page: str) -> list[tuple[int, int]] | None:
    """
    Return [(col_num, char_offset), ...] for the sample-column numbers in this
    page's "Analyse … Eenheid … 1 2 3 …" header line. Character offsets are only
    meaningful with layout-preserving text (pdftotext -layout); with column-
    compressed text they collapse and must not be used for value assignment.
    """
    for line in page.split("\n"):
        m = re.match(r"\s*Analyse\s+Eenheid\s+(\d.*)", line, re.IGNORECASE)
        if not m:
            continue
        tail_start = m.start(1)
        cols = [
            (int(cm.group(1)), tail_start + cm.start())
            for cm in re.finditer(r"(?<!\S)(\d+)(?!\S)", m.group(1))
        ]
        if cols:
            return cols
    return None


def _parse_data_row_positional(
    line: str,
    col_positions: list[tuple[int, int]],
) -> dict | None:
    """
    Parse one data row, assigning each value to the nearest sample column by
    character offset. Handles sparse rows where only some samples carry a value.
    Returns {"parameter", "unit", "values": {col_num: value}} or None.
    """
    stripped = line.strip()
    if not stripped:
        return None

    # Find the unit the same way _parse_data_row does (longest, rightmost,
    # whitespace-preceded).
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
    if best_match:
        unit = best_match.group(1)
        param_end, unit_end = best_match.start(), best_match.end()
    else:
        unitless = _UNITLESS_ROW_RE.match(stripped)
        if not unitless:
            return None
        unit = ""
        param_end = unit_end = unitless.end()

    left = stripped[:param_end].strip()
    # Map positions back to the ORIGINAL line's coordinate system (the header
    # offsets are line-relative), by adding the stripped leading whitespace.
    lead = len(line) - len(line.lstrip())
    values_start = lead + unit_end

    accred_match = re.match(r"^(S0|AC|[SQA])\s{1,}", left, re.IGNORECASE)
    param = left[accred_match.end():].strip() if accred_match else left.strip()
    param = re.sub(r"\s{2,}", " ", param)
    if not param:
        return None

    values: dict[int, str] = {}
    value_area = line[values_start:]
    for vm in re.finditer(r"(<\s*)?\d+(?:[.,]\d+)?", value_area):
        # Skip footnote markers ("3)") — a digit immediately followed by ")".
        rest = value_area[vm.end():vm.end() + 3].lstrip()
        if rest.startswith(")"):
            continue
        val_text = _normalise_value(vm.group())
        if not val_text:
            continue
        num_match = re.search(r"\d", vm.group())
        if num_match is None:
            continue
        abs_start = values_start + vm.start() + num_match.start()
        abs_end = values_start + vm.end()
        center = (abs_start + abs_end) / 2
        # Assign to the nearest still-unfilled column (ranking by distance
        # prevents two equal values from collapsing onto the same column).
        for col_num, col_pos in sorted(col_positions, key=lambda c: abs(center - c[1])):
            if col_num not in values:
                values[col_num] = val_text
                break

    if not values:
        return None
    return {"parameter": param, "unit": unit, "values": values}


# ── Main Parser ──────────────────────────────────────────────────────────

def parse_analytico_new(pages: List[str]) -> pd.DataFrame:
    """
    Parse an Analytico new/PoA format lab report from page texts.

    Parameters
    ----------
    pages : list[str]
        Page texts (already filtered to data pages only).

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
            sample_ids = [f"Sample_{i+1}" for i in range(n_samples)]
            print(f"      No sample names found, using placeholders: {sample_ids}")
        else:
            print("      ⚠️  Analytico new parser: no samples detected")
            return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    print(f"      Found {n_samples} samples: {sample_ids}")

    # 2. Parse data rows
    # Column numbers are 1-based and index into sample_ids; most certs show
    # the same 1..n_samples header throughout, but wide certs split columns
    # across blocks per page (e.g. "1 2 3 4 5" then "6 7 8") — track the
    # active block per page rather than assuming every row has n_samples values.
    rows = []
    current_columns = list(range(1, n_samples + 1))
    current_positions: list[tuple[int, int]] | None = None

    for page in pages:
        page_columns = _detect_page_columns(page)
        if page_columns:
            current_columns = page_columns
            # Refresh column offsets for this block (used for sparse-row recovery).
            current_positions = _detect_page_column_positions(page)

        for line in page.split("\n"):
            if _should_skip(line):
                continue

            parsed = _parse_data_row(line, len(current_columns))
            if parsed is not None:
                # Dense row — every column carries a value; assign left-to-right
                # in header-column order (unchanged, position-independent).
                for j, val in enumerate(parsed["values"]):
                    col_idx = current_columns[j] - 1
                    if 0 <= col_idx < len(sample_ids):
                        rows.append({
                            "sample_id": sample_ids[col_idx],
                            "parameter": parsed["parameter"],
                            "value": val,
                            "unit": parsed["unit"],
                        })
                continue

            # Sparse row — the strict parser rejected it because fewer samples
            # carry a value than there are columns (e.g. grain-size / laser
            # fractions ordered for only some samples). Recover it by assigning
            # each value to the nearest column by character offset.
            if current_positions:
                parsed_sparse = _parse_data_row_positional(line, current_positions)
                if parsed_sparse is not None:
                    for col_num, val in parsed_sparse["values"].items():
                        col_idx = col_num - 1
                        if 0 <= col_idx < len(sample_ids):
                            rows.append({
                                "sample_id": sample_ids[col_idx],
                                "parameter": parsed_sparse["parameter"],
                                "value": val,
                                "unit": parsed_sparse["unit"],
                            })

    df = pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit"])
    print(f"      Extracted {len(df)} rows from Analytico new parser")
    return df


# ── Analytico outsourcing envelope (Case D) ──────────────────────────────
#
# An Analytico outsourcing envelope is an Analytico cert whose sole analytical
# line is "Extern onderzoek → Uitb.ond.AgroWageningen" (lab L122, method W0004).
# The real data is embedded BemestingsWijzer pages appended after the cover.
#
# Two-hop MV-recovery:
#   1. Parse cover → {monsternummer: MV-name} (e.g. {14777333: "MV01 (S1)"})
#   2. Run BW parser on embedded pages → sample_id = BW-header monsternummer
#   3. Rename sample_ids via the map → sample_id becomes "MV01 (S1)"
#
# Failed recoveries (monsternummer not in map) → emitted with
# __meta_mv_recovery_failed so the merger flags them instead of treating as
# genuine orphans.

# Cover sample-mapping line: "1   MV01 (S1)   Waterbodem ...   14777333"
# Captures: (line_nr, mv_name_tokens, analytico_monsternr)
_COVER_MAP_RE = re.compile(
    r"^(\d+)\s{2,}(MV\d+[^\n]*?)\s{2,}(?:Waterbodem|Grond|Bodem|Sediment).*?(\d{7,})\s*$",
    re.MULTILINE | re.IGNORECASE,
)
_COVER_MONSTERNR_TAIL_RE = re.compile(r"(\d{7,})\s*$")


def _parse_envelope_cover(pages: List[str]) -> dict[str, str]:
    """
    Build {analytico_monsternummer: MV-name} from the envelope cover page.

    Tries the structured _COVER_MAP_RE first; falls back to scanning for
    long numbers at line ends adjacent to MV-name patterns.
    Returns empty dict if parsing fails (triggers failed-recovery guard).
    """
    mv_map: dict[str, str] = {}

    full = "\n".join(pages)
    for m in _COVER_MAP_RE.finditer(full):
        mv_tokens = m.group(2).strip().split()
        # Reconstruct "MV01 (S1)" from tokens
        if len(mv_tokens) >= 2 and _LAYER_SUFFIX_RE.match(mv_tokens[1]):
            mv_name = f"{mv_tokens[0]} {mv_tokens[1]}"
        else:
            mv_name = mv_tokens[0] if mv_tokens else m.group(2).strip()
        monsternr = m.group(3).strip()
        mv_map[monsternr] = mv_name

    if mv_map:
        return mv_map

    # Fallback: scan each line for "MV\d+" adjacent to a long number
    for line in full.split("\n"):
        mv_m = re.search(r"(MV\d+\s*\(S\d+\)|MV\d+)", line, re.IGNORECASE)
        nr_m = _COVER_MONSTERNR_TAIL_RE.search(line)
        if mv_m and nr_m:
            monsternr = nr_m.group(1).strip()
            raw = mv_m.group(1).strip()
            # Normalise spacing: "MV01 (S1)" or "MV01(S1)"
            mv_name = re.sub(r"\s*\(\s*(S\d+)\s*\)", r" (\1)", raw)
            mv_map[monsternr] = mv_name

    return mv_map


def parse_analytico_envelope(pages: List[str]) -> pd.DataFrame:
    """
    Parse an Analytico outsourcing envelope (Case D).

    Steps:
      1. Build {monsternummer → MV-name} from the cover.
      2. Run the BemestingsWijzer parser on embedded pages.
      3. Rename each BW sample_id (monsternummer) to its MV-name.
      4. Emit __meta_mv_recovery_failed for any monsternummer not in the map
         (false-orphan guard — must NOT auto-score-solo).
    """
    from pipeline.parsers.parser_bemestingswijzer import parse_bemestingswijzer

    mv_map = _parse_envelope_cover(pages)
    if not mv_map:
        print("      ⚠️  Analytico envelope: cover parse yielded no monsternummer→MV map")

    bw_df = parse_bemestingswijzer(pages)
    if bw_df.empty:
        print("      ⚠️  Analytico envelope: embedded BW parser found no data")
        return bw_df

    rows: list[dict] = []
    for _, row in bw_df.iterrows():
        original_monsternr = str(row["sample_id"])
        if original_monsternr in mv_map:
            mv_name = mv_map[original_monsternr]
            rows.append({
                "sample_id": mv_name,
                "parameter": row["parameter"],
                "value": row["value"],
                "unit": row.get("unit", ""),
            })
        else:
            # Emit a failed-recovery sentinel so the merger can distinguish
            # this from a genuine orphan BW (§4d ⚠ AMENDMENT).
            sentinel_id = f"FAILED_RECOVERY_{original_monsternr}"
            rows.append({
                "sample_id": sentinel_id,
                "parameter": "__meta_mv_recovery_failed",
                "value": original_monsternr,
                "unit": "",
            })
            print(
                f"      ⚠️  Analytico envelope: monsternummer {original_monsternr!r} "
                f"not found in cover map {mv_map} — marking as FAILED_RECOVERY"
            )

    df = pd.DataFrame(rows, columns=["sample_id", "parameter", "value", "unit"])
    print(f"      Extracted {len(df)} rows from Analytico envelope parser (Case D)")
    return df
