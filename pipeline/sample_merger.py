"""
sample_merger.py
----------------
Pairs WBO (waterbodemonderzoek) samples with their agronomic/nutrient supplement
reports *before* CBC scoring, replacing the previous behaviour of scoring each
report independently and averaging.

Architecture
------------
This module is an upstream data-prep step invoked at project level after
per-sample extraction and before run_cbc().  It operates entirely on
already-extracted parameter rows from extracted_parameters — no re-parsing.

Five pairing cases:
  A – AQUON WBO ↔ AQUON nutrient supplement
  B – Eurofins Analytico WBO ↔ standalone Eurofins Agro BemestingsWijzer
  C – Eurofins Omegam WBO ↔ Omegam-envelope BemestingsWijzer (embedded)
  D – Eurofins Analytico WBO ↔ Analytico-envelope BemestingsWijzer
  E – AL-West WBO ↔ standalone BemestingsWijzer, by sample name

Universal rules (§1):
  1.1  WBO wins on any parameter overlap; BW value retained for display only.
  1.2  Supplement parameters fill gaps (union); never displace WBO values.
  1.3  Grain-size hierarchy: WBO (laser MD + gravimetric Lutum) > BW NIRS 50µm.
  1.4  Sampling date is NOT a match guard.

A WBO sample pairs with one supplement; a supplement may serve several WBO
samples of one document (Case C keys on the MV number alone, so every layer of
an MV takes its BemestingsWijzer). When matches span documents on one side (a
re-issued report, a duplicate upload), none of them is paired: the group is a
conflict for the user to resolve; a copy with identical values (the same
certificate in two files) is set aside first and does not count. The user's stored choices
(pair these two, keep these two separate) override the automatic matching.

Orphan handling:
  Case A supplement → NOT scored (unmatched_orphan; the user can pair it by hand).
  Cases B–E BW    → scored solo with rough-mapped 50µm NIRS grain-size (§1.3
                     rule (b): BW Klei→Lutum, Silt→Silt, Zand→Zand).
  Case D failed MV recovery → flag_for_review (false-orphan guard, never
                               auto-score-solo, §4d ⚠ AMENDMENT).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from pipeline.matcher_config import ALIAS_MAP, AVERAGE_ON_LAB_DISAGREEMENT

# ── Source-format role classification ────────────────────────────────────

#: Formats that indicate a WBO (authoritative environmental) report
_WBO_FORMATS: frozenset[str] = frozenset({
    "aquon", "analytico_new", "analytico_old", "omegam", "synlab", "alwest",
})

#: Formats that indicate a supplement (agronomic / nutrient) report
_SUPPLEMENT_FORMATS: frozenset[str] = frozenset({
    "bemestingswijzer", "bemestingswijzer_standalone", "analytico_envelope",
})

# Case A supplement is detected by AQUON format + presence of Opmerking cross-ref
# (no grain-size, no metals).  Everything else follows from source_format.


def get_report_role(source_format: str) -> str:
    """
    Return 'wbo', 'supplement', or 'unknown' for a given source_format.

    'unknown' → the merger will skip the document and warn.
    """
    if source_format in _WBO_FORMATS:
        return "wbo"
    if source_format in _SUPPLEMENT_FORMATS:
        return "supplement"
    return "unknown"


def is_case_a_supplement(source_format: str, param_names: list[str]) -> bool:
    """
    True when an AQUON document is the Case A nutrient supplement, not the WBO.

    Heuristic: AQUON format + has __meta_opmerking_monsternummer (cross-ref
    to the WBO monsternummer emitted by parser_aquon when it finds the Opmerking
    line).  Falls back to checking for grain-size absence.
    """
    if source_format != "aquon":
        return False
    lower = [p.lower() for p in param_names]
    has_opmerking = any("__meta_opmerking_monsternummer" in p for p in lower)
    has_grain_size = any(
        "korrelgrootte" in p or "lutum" in p or "silt" in p or "klei" in p
        for p in lower
        if "cec" not in p and "humus" not in p  # Klei-humus (CEC) is not grain size
    )
    return has_opmerking and not has_grain_size


# ── Data classes ──────────────────────────────────────────────────────────

@dataclass
class MatchKey:
    case: str          # "A", "B", "C", or "D"
    point: str         # normalised point / MV number (no leading zeros)
    layer: str | None  # layer label e.g. "S1"; None for Case C (MV-only)

    def __hash__(self):
        return hash((self.case, self.point, self.layer))

    def __eq__(self, other):
        if not isinstance(other, MatchKey):
            return False
        return (self.case == other.case
                and self.point == other.point
                and self.layer == other.layer)


@dataclass
class OverlapRecord:
    param: str
    wbo_value: str
    wbo_unit: str
    supplement_value: str
    supplement_unit: str
    resolution: str = "wbo"   # "wbo" (WBO value scored) or "averaged"


@dataclass
class DocumentSample:
    """Extracted rows for one (document_id, sample_id) pair."""
    document_id: str
    sample_id: str
    source_format: str
    role: str           # "wbo", "supplement", "unknown"
    rows: list[dict]    # list of {parameter, value, unit, ...} dicts

    @property
    def param_names(self) -> list[str]:
        return [r.get("parameter", "") for r in self.rows]

    def meta_value(self, key: str) -> str | None:
        """Return the value of a __meta_* parameter, or None."""
        for r in self.rows:
            if r.get("parameter", "").lower() == key.lower():
                return str(r.get("value", "") or "")
        return None

    def is_failed_recovery(self) -> bool:
        return any(r.get("parameter", "") == "__meta_mv_recovery_failed"
                   for r in self.rows)


@dataclass
class MergedPairing:
    wbo: DocumentSample
    supplement: DocumentSample
    case: str                       # "A".."D", or "manual" for a pair the user made
    match_key: MatchKey
    merged_rows: list[dict]         # union, WBO wins on overlap
    overlap_records: list[OverlapRecord]
    grain_size_source: str          # "wbo" or "supplement"
    manual: bool = False            # made by the user, not by the key match
    # Other documents holding an identical copy of a side (same name, same
    # values), set aside instead of being reported as a conflict.
    wbo_duplicate_document_ids: list[str] = field(default_factory=list)
    supplement_duplicate_document_ids: list[str] = field(default_factory=list)


@dataclass
class OrphanSample:
    doc_sample: DocumentSample
    # "standalone", "unmatched_orphan", "failed_mv_recovery", or
    # "pairing_conflict" while the sample is part of an unresolved conflict.
    orphan_status: str
    grain_size_mapped: bool = False  # True when rough BW grain-size was applied


@dataclass(frozen=True)
class PairChoice:
    """The user's decision about one WBO sample and one supplement sample.

    choice is "pair" (merge these two, whatever the keys say) or "separate"
    (never merge these two automatically). Sample ids are the names the
    merger works with, not stored ids.
    """
    wbo_document_id: str
    wbo_sample_id: str
    supplement_document_id: str
    supplement_sample_id: str
    choice: str


@dataclass
class Candidate:
    """A WBO and a supplement sample whose keys match."""
    wbo: DocumentSample
    supplement: DocumentSample
    case: str
    match_key: MatchKey


@dataclass
class PairingConflict:
    """Samples whose keys match more than one sample on the other side.

    None of them is paired until the user picks; each candidate is a pair the
    user can choose.
    """
    candidates: list[Candidate]


@dataclass
class MergeProposal:
    pairings: list[MergedPairing] = field(default_factory=list)
    wbo_only: list[OrphanSample] = field(default_factory=list)
    orphan_supplements: list[OrphanSample] = field(default_factory=list)
    failed_recoveries: list[OrphanSample] = field(default_factory=list)
    conflicts: list[PairingConflict] = field(default_factory=list)


# ── Key extraction: Case A (AQUON) ───────────────────────────────────────

_ZERO_PAD_RE = re.compile(r"^0+(\d+)$")


def _strip_zero_pad(s: str) -> str:
    m = _ZERO_PAD_RE.match(s)
    return m.group(1) if m else s


def _extract_key_case_a(sample: DocumentSample) -> MatchKey | None:
    """
    Extract layer+point from Monsterpuntcode.

    WBO:        W25VR0301_S1  →  layer=S1, point=301
    Supplement: BB_S1_301     →  layer=S1, point=301

    Rules: strip zero-padding, ignore alphabetic prefixes, ignore token order.
    Tokens are split on _ / - / whitespace then classified:
      - Exactly "S" + digits → layer (e.g. S1, S2)
      - Pure digits → point candidate
      - Mixed alphanum like "W25VR0301" → extract trailing digit run as point
    """
    mpc = sample.meta_value("__meta_monsterpuntcode")
    if not mpc:
        return None

    tokens = re.split(r"[_\-\s]+", mpc.strip().upper())

    layer: str | None = None
    point: str | None = None

    for tok in tokens:
        if re.match(r"^S\d+$", tok):
            layer = tok
        elif re.match(r"^\d+$", tok):
            point = _strip_zero_pad(tok)
        else:
            # Extract trailing digit run from compound tokens like "W25VR0301"
            m = re.search(r"(\d+)$", tok)
            if m and point is None:
                candidate = _strip_zero_pad(m.group(1))
                # Only accept as point if it's >= 2 digits (avoids "25" in "W25VR")
                # and the prefix before it is not purely numeric (S-layer guard)
                prefix = tok[:m.start()]
                if not re.match(r"^S$", prefix) and len(candidate) >= 2:
                    point = candidate

    if layer and point:
        return MatchKey(case="A", point=point, layer=layer)
    return None


# ── Key extraction: Case B (Analytico WBO ↔ standalone BW) ──────────────

# BW sample name: "BC BW-23-S1"  →  point=23, layer=S1
# WBO sample name: "BW_23-S1"    →  point=23, layer=S1
_CASE_B_RE = re.compile(
    r"(?:BC\s+)?BW[-_]?(\d+)[-_](S\d+)",
    re.IGNORECASE,
)


def _extract_key_case_b(sample: DocumentSample) -> MatchKey | None:
    m = _CASE_B_RE.search(sample.sample_id)
    if m:
        # Strip leading zeros, as cases A, C and D do. Without it "BW-023-S1"
        # and "BW-23-S1" are different keys and the pair never matches.
        return MatchKey(case="B", point=_strip_zero_pad(m.group(1)), layer=m.group(2).upper())
    return None


# ── Key extraction: Case C (Omegam WBO ↔ Omegam-envelope BW) ────────────

# Location ref: "ALE5_OW_MV34_S (80-100)"  → MV=34
# Also handles double underscore: "ALE5_OW__MV65"
_MV_NUMBER_RE = re.compile(r"MV(\d+)", re.IGNORECASE)


def _extract_mv_from_ref(ref: str) -> str | None:
    m = _MV_NUMBER_RE.search(ref)
    return _strip_zero_pad(m.group(1)) if m else None


def _extract_key_case_c(sample: DocumentSample) -> MatchKey | None:
    """
    For WBO: read __meta_monsterreferentie (e.g. "ALE5_OW_MV34_S (80-100)") → MV=34.
    For BW:  the sample_id is the location string directly (after Omegam envelope parsing).
    Ignore ALE5/HW/OW/depth/(xx-yy)/double-underscore; MV-number is the whole key.
    """
    ref = sample.meta_value("__meta_monsterreferentie") or sample.sample_id
    mv = _extract_mv_from_ref(ref)
    if mv:
        return MatchKey(case="C", point=mv, layer=None)

    # BW embedded in Omegam envelope: sample_id might already be location-like
    mv_direct = _extract_mv_from_ref(sample.sample_id)
    if mv_direct:
        return MatchKey(case="C", point=mv_direct, layer=None)

    return None


# ── Key extraction: Case D (Analytico WBO ↔ Analytico-envelope BW) ──────

# Sample descriptor: "MV01 (S1)"  →  point=01 → "1", layer=S1
_CASE_D_RE = re.compile(r"(MV\d+)\s*\((S\d+)\)", re.IGNORECASE)


def _extract_key_case_d(sample: DocumentSample) -> MatchKey | None:
    m = _CASE_D_RE.search(sample.sample_id)
    if m:
        point = _strip_zero_pad(re.sub(r"^MV", "", m.group(1), flags=re.IGNORECASE))
        layer = m.group(2).upper()
        return MatchKey(case="D", point=point, layer=layer)
    return None


# ── Key extraction: Case E (AL-West WBO ↔ standalone BW) ────────────────

def _extract_key_case_e(sample: DocumentSample) -> MatchKey | None:
    """The sample name both reports print: "WBMM02".

    AL-West stores its lab number ("507216") as the sample id and the name the
    client gave the sample as its monsterreferentie; the BW uses that name as
    its sample id. Case and spacing are ignored.
    """
    name = sample.meta_value("__meta_monsterreferentie") or sample.sample_id
    name = re.sub(r"\s+", "", name).upper()
    return MatchKey(case="E", point=name, layer=None) if name else None


# ── Case auto-detection ───────────────────────────────────────────────────

def _detect_case(wbo: DocumentSample, supplement: DocumentSample) -> str | None:
    """
    Determine which case applies from the source formats of the two documents.

    Returns "A" to "E", or None if the combination is unrecognised.
    """
    wf = wbo.source_format
    sf = supplement.source_format

    if wf == "aquon" and sf == "aquon":
        return "A"
    if wf in {"analytico_new", "analytico_old"} and sf in {
        "bemestingswijzer", "bemestingswijzer_standalone"
    }:
        return "B"
    if wf == "omegam" and sf in {"bemestingswijzer", "bemestingswijzer_standalone"}:
        return "C"
    if wf in {"analytico_new", "analytico_old"} and sf == "analytico_envelope":
        return "D"
    if wf == "alwest" and sf in {"bemestingswijzer", "bemestingswijzer_standalone"}:
        return "E"

    return None


def _extract_key(sample: DocumentSample, case: str) -> MatchKey | None:
    """Dispatch to the correct key extractor for the given case."""
    if case == "A":
        return _extract_key_case_a(sample)
    if case == "B":
        return _extract_key_case_b(sample)
    if case == "C":
        return _extract_key_case_c(sample)
    if case == "D":
        return _extract_key_case_d(sample)
    if case == "E":
        return _extract_key_case_e(sample)
    return None


# ── BW grain-size rough-mapping (OPEN #1 answer: (b)) ────────────────────
#
# When a BemestingsWijzer has no WBO partner (orphan) it scores solo with its
# NIRS 50µm grain-size rough-mapped by label:
#   BW Klei (<2µm)  → Lutum (fractie < 2um)
#   BW Silt (2-50µm)→ Silt (2um < fractie < 63um)   [50µm vs 63µm boundary acknowledged]
#   BW Zand (>50µm) → Zand (63um < fractie < 2mm)   [50µm vs 63µm boundary acknowledged]
#   BW Slib (<16µm) → Minerale Delen < 16um
#
# Flag all rough-mapped values with unit suffix to make the mismatch visible.

_BW_GRAIN_MAP: dict[str, str] = {
    # Keys are lowercased substrings that appear in BW parameter names
    "klei (<2":      "Lutum (fractie < 2um)",
    "klei (<2µm)":   "Lutum (fractie < 2um)",
    "silt (2-50":    "Silt (2um < fractie < 63um)",
    "silt (2-50µm)": "Silt (2um < fractie < 63um)",
    "zand (>50":     "Zand (63um < fractie < 2mm)",
    "zand (>50µm)":  "Zand (63um < fractie < 2mm)",
    "slib (<16":     "Minerale Delen < 16um",
    "slib (<16µm)":  "Minerale Delen < 16um",
}


def map_bw_grain_size_for_orphan(rows: list[dict]) -> list[dict]:
    """
    Return a copy of rows with BW 50µm NIRS grain-size parameters renamed to
    the nearest WBO canonical name.  Renamed rows get a unit suffix
    "%(BW-NIRS-50um)" to mark the method mismatch.  Non-grain-size rows are
    returned unchanged.
    """
    result: list[dict] = []
    for row in rows:
        param_lower = row.get("parameter", "").lower()
        mapped_canon: str | None = None
        for key, canon in _BW_GRAIN_MAP.items():
            if key in param_lower:
                mapped_canon = canon
                break
        if mapped_canon:
            new_row = dict(row)
            new_row["parameter"] = mapped_canon
            new_row["unit"] = "%(BW-NIRS-50um)"
            result.append(new_row)
        else:
            result.append(dict(row))
    return result


# ── Merge function ────────────────────────────────────────────────────────

def _is_grain_size_param(param: str) -> bool:
    p = param.lower()
    # "Klei-humus (CEC)" names the clay-humus complex, not the clay fraction.
    # Matching it on "klei" dropped CEC from every merge whose WBO had grain size.
    if "cec" in p or "humus" in p:
        return False
    # Omegam names its sieve series "fractie < 63 um" with no other keyword.
    # Missing it made an Omegam WBO look grain-size-less, so the BW's NIRS
    # grain size was merged in next to the WBO's laser series.
    if re.search(r"fractie\s*<\s*[\d.,]+\s*(um|µm|mm)", p):
        return True
    return any(kw in p for kw in (
        "lutum", "silt", "zand", "slib", "korrelgrootte", "klei", "leem",
        "raw_range", "raw_cum", "minerale delen",
    ))


def merge_sample_params(
    wbo_rows: list[dict],
    supplement_rows: list[dict],
    supplement_format: str,
) -> tuple[list[dict], list[OverlapRecord]]:
    """
    Merge WBO and supplement parameter rows.

    Rules (§1.1 / §1.2 / §1.3):
    - WBO rows always go in as-is (authoritative).
    - Supplement fills gaps: a supplement row for parameter P is included ONLY
      when no WBO row covers the same parameter.
    - When both report the same parameter (overlap):
        * The WBO row is kept for scoring (already included above).
        * The supplement row is added with parameter name prefixed "__bw__"
          so downstream systems can display both values.
        * Exception: for canonicals in AVERAGE_ON_LAB_DISAGREEMENT (organische
          stof: the labs measure samples of a sample at different times, and
          neither is more right) the scored WBO row carries the mean of both
          percentages. The overlap counts by canonical there, not only by an
          identical name.
    - Grain-size: if the WBO provides any grain-size fraction, BW grain-size
      fractions are excluded (not even retained for display) — they would
      confuse the matcher with competing values on the same canonical.
      BW grain-size is included ONLY when the WBO has no grain-size at all.

    Returns (merged_rows, overlap_records).
    """
    overlap_records: list[OverlapRecord] = []

    wbo_param_lower: dict[str, dict] = {
        r.get("parameter", "").lower(): r for r in wbo_rows
    }
    wbo_has_grain_size = any(
        _is_grain_size_param(p) for p in wbo_param_lower
    )

    wbo_by_averaged: dict[str, dict] = {}
    for r in wbo_rows:
        canonical = _averaged_canonical(r.get("parameter", ""))
        if canonical:
            wbo_by_averaged.setdefault(canonical, r)

    merged = list(wbo_rows)

    for row in supplement_rows:
        param = row.get("parameter", "")
        param_lower = param.lower()

        # Skip __meta_* and __bw__* — they are handled separately
        if param_lower.startswith("__"):
            continue

        # Grain-size from supplement: skip when WBO already has any grain-size
        if _is_grain_size_param(param) and wbo_has_grain_size:
            continue

        averaged = _averaged_canonical(param)
        wbo_row = wbo_param_lower.get(param_lower)
        if wbo_row is None and averaged:
            wbo_row = wbo_by_averaged.get(averaged)

        if wbo_row is not None:
            # Overlap: retain supplement value for display under a __bw__ alias
            record = OverlapRecord(
                param=param,
                wbo_value=str(wbo_row.get("value", "")),
                wbo_unit=str(wbo_row.get("unit", "")),
                supplement_value=str(row.get("value", "")),
                supplement_unit=str(row.get("unit", "")),
            )
            position = next((i for i, r in enumerate(merged) if r is wbo_row), None)
            mean = _mean_percent(wbo_row, row) if averaged and position is not None else None
            if mean is not None:
                merged[position] = {**wbo_row, "value": f"{mean:g}"}
                record.resolution = "averaged"
            overlap_records.append(record)
            display_row = dict(row)
            display_row["parameter"] = f"__bw__{param}"
            merged.append(display_row)
        else:
            # Gap filled by supplement
            merged.append(dict(row))

    return merged, overlap_records


def _averaged_canonical(param: str) -> str | None:
    """The canonical a row aliases to, if lab disagreement on it is averaged."""
    info = ALIAS_MAP.get(param.lower().strip())
    canonical = info["canonical"] if info else None
    return canonical if canonical in AVERAGE_ON_LAB_DISAGREEMENT else None


def _mean_percent(wbo_row: dict, supplement_row: dict) -> float | None:
    """Mean of two plain-percentage values, or None when either is not one
    (a detection limit, an MD-basis unit, or no number at all)."""
    values = []
    for row in (wbo_row, supplement_row):
        unit = str(row.get("unit", "")).lower().strip()
        if not unit.startswith("%") or "md" in unit or "min" in unit:
            return None
        try:
            values.append(float(str(row.get("value", "")).strip().replace(",", ".")))
        except ValueError:
            return None
    return round(sum(values) / len(values), 4)


# ── Pairing engine ────────────────────────────────────────────────────────

def propose_pairings(
    document_samples: list[DocumentSample],
    choices: list[PairChoice] | None = None,
) -> MergeProposal:
    """
    Pair WBO and supplement samples from one project's documents.

    1. Every WBO/supplement combination whose case is recognised and whose
       keys match is a candidate, unless the user chose to keep it separate.
    2. Pairs the user chose are made first; their samples take no other pair.
    3. Candidates that share a sample form a group. A group is paired when
       each WBO sample in it has one candidate and each supplement's WBO
       samples come from one document; otherwise it is a conflict and none
       of it is paired.
    4. Everything left over is a WBO on its own or an orphan supplement.
    """
    proposal = MergeProposal()
    choices = choices or []

    failed: list[DocumentSample] = []
    wbo_samples: list[DocumentSample] = []
    supplement_samples: list[DocumentSample] = []
    for ds in document_samples:
        if ds.is_failed_recovery():
            failed.append(ds)
        elif ds.role == "wbo":
            wbo_samples.append(ds)
        elif ds.role == "supplement":
            supplement_samples.append(ds)
        # "unknown" role (e.g. a hand-entered template) takes no part in pairing.
    duplicates: dict[tuple[str, str, str], list[str]] = {}
    wbo_samples = _set_aside_identical(wbo_samples, duplicates)
    supplement_samples = _set_aside_identical(supplement_samples, duplicates)

    separate = {
        (c.wbo_document_id, c.wbo_sample_id, c.supplement_document_id, c.supplement_sample_id)
        for c in choices if c.choice == "separate"
    }
    candidates: list[Candidate] = []
    for wbo in wbo_samples:
        for supp in supplement_samples:
            if (wbo.document_id, wbo.sample_id, supp.document_id, supp.sample_id) in separate:
                continue
            case = _detect_case(wbo, supp)
            if case is None:
                continue
            mk_wbo = _extract_key(wbo, case)
            if mk_wbo is not None and mk_wbo == _extract_key(supp, case):
                candidates.append(Candidate(wbo=wbo, supplement=supp, case=case, match_key=mk_wbo))

    # A WBO sample takes one supplement. A supplement may serve several WBO
    # samples of one document: Case C keys on the MV number alone, so the
    # layers of one MV (…_S, …_V, …_P) all take that MV's BemestingsWijzer.
    taken: set[tuple[str, str, str]] = set()
    supplement_wbo_document: dict[tuple[str, str, str], str] = {}
    for pair in _chosen_pairs(choices, [*wbo_samples, *failed], [*supplement_samples, *failed]):
        wbo, supp = pair
        if _side(wbo) in taken or supplement_wbo_document.get(_side(supp), wbo.document_id) != wbo.document_id:
            continue
        proposal.pairings.append(_make_pairing(
            wbo, supp, _detect_case(wbo, supp) or "manual", MatchKey("manual", "", None), manual=True,
            duplicates=duplicates,
        ))
        taken.update({_side(wbo), _side(supp)})
        supplement_wbo_document[_side(supp)] = wbo.document_id

    open_candidates = [c for c in candidates if _side(c.wbo) not in taken and _side(c.supplement) not in taken]
    in_conflict: set[tuple[str, str, str]] = set()
    for group in _connected_candidates(open_candidates):
        if _unambiguous(group):
            for c in group:
                proposal.pairings.append(_make_pairing(c.wbo, c.supplement, c.case, c.match_key,
                                                       duplicates=duplicates))
                taken.update({_side(c.wbo), _side(c.supplement)})
        else:
            proposal.conflicts.append(PairingConflict(candidates=group))
            for c in group:
                in_conflict.update({_side(c.wbo), _side(c.supplement)})

    for ds in failed:
        if _side(ds) not in taken:
            proposal.failed_recoveries.append(OrphanSample(doc_sample=ds, orphan_status="failed_mv_recovery"))

    for wbo in wbo_samples:
        if _side(wbo) not in taken:
            status = "pairing_conflict" if _side(wbo) in in_conflict else "standalone"
            proposal.wbo_only.append(OrphanSample(doc_sample=wbo, orphan_status=status))

    for supp in supplement_samples:
        if _side(supp) in taken:
            continue
        status = "pairing_conflict" if _side(supp) in in_conflict else "unmatched_orphan"
        if supp.source_format == "aquon":
            # Case A supplement without a WBO → unscored (§2)
            proposal.orphan_supplements.append(OrphanSample(doc_sample=supp, orphan_status=status))
        else:
            # Cases B–E BW → score solo with rough-mapped grain-size (§3/§4/§4d + OPEN #1 (b))
            proposal.orphan_supplements.append(OrphanSample(
                doc_sample=DocumentSample(
                    document_id=supp.document_id,
                    sample_id=supp.sample_id,
                    source_format=supp.source_format,
                    role=supp.role,
                    rows=map_bw_grain_size_for_orphan(supp.rows),
                ),
                orphan_status=status,
                grain_size_mapped=True,
            ))

    return proposal


def _unambiguous(group: list[Candidate]) -> bool:
    """True when every WBO sample in the group matches one supplement and
    every supplement's WBO samples come from one document.

    Matches spanning two documents on one side mean a duplicate or re-issued
    report, which only the user can resolve.
    """
    per_wbo: dict[tuple[str, str, str], int] = {}
    documents_per_supplement: dict[tuple[str, str, str], set[str]] = {}
    for c in group:
        per_wbo[_side(c.wbo)] = per_wbo.get(_side(c.wbo), 0) + 1
        documents_per_supplement.setdefault(_side(c.supplement), set()).add(c.wbo.document_id)
    return (all(count == 1 for count in per_wbo.values())
            and all(len(docs) == 1 for docs in documents_per_supplement.values()))


def _side(ds: DocumentSample) -> tuple[str, str, str]:
    """One report's sample: a combined PDF holds a WBO and a supplement
    sample under the same document and sample id, told apart by role."""
    return (ds.document_id, ds.sample_id, ds.role)


def _make_pairing(
    wbo: DocumentSample, supp: DocumentSample, case: str, match_key: MatchKey, *, manual: bool = False,
    duplicates: dict[tuple[str, str, str], list[str]] | None = None,
) -> MergedPairing:
    merged_rows, overlaps = merge_sample_params(wbo.rows, supp.rows, supp.source_format)
    grain_src = "wbo" if any(_is_grain_size_param(r.get("parameter", "")) for r in wbo.rows) else "supplement"
    duplicates = duplicates or {}
    return MergedPairing(
        wbo=wbo, supplement=supp, case=case, match_key=match_key, merged_rows=merged_rows,
        overlap_records=overlaps, grain_size_source=grain_src, manual=manual,
        wbo_duplicate_document_ids=list(duplicates.get(_side(wbo), [])),
        supplement_duplicate_document_ids=list(duplicates.get(_side(supp), [])),
    )


def _set_aside_identical(
    samples: list[DocumentSample],
    duplicates: dict[tuple[str, str, str], list[str]],
) -> list[DocumentSample]:
    """Keep one of each set of identical samples from different documents.

    The same certificate often arrives twice (a report and a compound report
    that contains it). Identical means same name, format and values; metadata
    rows are ignored, as they name the file rather than the sample. The copy
    in the lowest document id is kept, and the others are recorded in
    `duplicates` under it. A copy with any different value is kept, so a
    revised report still becomes a conflict.
    """
    kept: dict[tuple, DocumentSample] = {}
    set_aside: set[tuple[str, str, str]] = set()
    for ds in sorted(samples, key=lambda d: (d.document_id, d.sample_id)):
        content = tuple(sorted(
            (str(r.get("parameter") or ""), str(r.get("value") or ""), str(r.get("unit") or ""))
            for r in ds.rows if not str(r.get("parameter") or "").startswith("__meta_")
        ))
        key = (ds.sample_id, ds.source_format, content)
        first = kept.get(key)
        if first is not None and first.document_id != ds.document_id:
            duplicates.setdefault(_side(first), []).append(ds.document_id)
            set_aside.add(_side(ds))
        else:
            kept[key] = ds
    return [ds for ds in samples if _side(ds) not in set_aside]


def _chosen_pairs(
    choices: list[PairChoice],
    wbo_side: list[DocumentSample],
    supplement_side: list[DocumentSample],
) -> list[tuple[DocumentSample, DocumentSample]]:
    """The user's "pair" choices whose two samples are both present.

    A choice names a WBO-side and a supplement-side sample; a combined PDF
    has both under one id, so each side is looked up among its own role.
    A failed MV recovery is a supplement whose key could not be read, which
    is exactly what a hand pairing is for, so it may take part.
    """
    def index(samples, role):
        found = {}
        for ds in samples:
            if ds.role == role or (role == "supplement" and ds.is_failed_recovery()):
                found.setdefault((ds.document_id, ds.sample_id), ds)
        return found

    wbos, supps = index(wbo_side, "wbo"), index(supplement_side, "supplement")
    pairs = []
    for c in choices:
        if c.choice != "pair":
            continue
        wbo = wbos.get((c.wbo_document_id, c.wbo_sample_id))
        supp = supps.get((c.supplement_document_id, c.supplement_sample_id))
        if wbo is not None and supp is not None:
            pairs.append((wbo, supp))
    return pairs


def _connected_candidates(candidates: list[Candidate]) -> list[list[Candidate]]:
    """Group candidates that share a sample, directly or through others."""
    groups: list[list[Candidate]] = []
    group_of: dict[tuple[str, str, str], int] = {}
    for c in candidates:
        ids = {group_of[s] for s in (_side(c.wbo), _side(c.supplement)) if s in group_of}
        if not ids:
            groups.append([c])
            target = len(groups) - 1
        else:
            target = min(ids)
            for other in sorted(ids - {target}, reverse=True):
                groups[target].extend(groups[other])
                groups[other] = []
            groups[target].append(c)
        for member in groups[target]:
            group_of[_side(member.wbo)] = target
            group_of[_side(member.supplement)] = target
    return [g for g in groups if g]


# ── Project-level helpers ─────────────────────────────────────────────────
# Used by backend/app/services/merger_service.py and the testing site, so the
# rows the merge scores are built by one piece of code.

def group_into_document_samples(raw_rows: list[dict]) -> list[DocumentSample]:
    """
    Group flat extracted_parameters rows into DocumentSample objects, one per
    (document_id, sample_id) pair, and per report role within it: a combined
    PDF (WBO certificate + BW envelope) yields both a WBO and a supplement
    sample under the same document and sample id, which can then be paired.
    """
    groups: dict[tuple[str, str, str], list[dict]] = {}
    formats: dict[tuple[str, str, str], str] = {}

    for row in raw_rows:
        sf = row.get("source_format") or ""
        key = (row["document_id"], row["sample_id"], get_report_role(sf))
        groups.setdefault(key, []).append(row)
        if sf:
            formats[key] = sf

    result: list[DocumentSample] = []
    for (doc_id, sample_id, format_role), rows in groups.items():
        source_format = formats.get((doc_id, sample_id, format_role), "")
        param_names = [r.get("parameter", "") for r in rows]
        role = get_report_role(source_format)

        # Case A: an AQUON document can be either WBO or supplement
        if role == "wbo" and is_case_a_supplement(source_format, param_names):
            role = "supplement"

        result.append(DocumentSample(
            document_id=doc_id,
            sample_id=sample_id,
            source_format=source_format,
            role=role,
            rows=rows,
        ))

    return result


def rows_for_role(rows: list[dict], role: str) -> list[dict]:
    """The rows of one report ("wbo" or "supplement") among a stored
    (document, sample)'s rows.

    Only a combined PDF stores both roles under one document and sample id;
    there the other report's rows are dropped. Otherwise all rows are the
    report's own and are returned unchanged, so an AQUON Case A supplement,
    whose format reads as WBO, keeps its rows.
    """
    roles = {get_report_role(r.get("source_format") or "") for r in rows}
    if not {"wbo", "supplement"} <= roles:
        return rows
    return [r for r in rows if get_report_role(r.get("source_format") or "") == role]


def merged_sample_id(wbo_id: str, supp_id: str) -> str:
    """Stable deterministic ID for a merged (WBO + supplement) sample."""
    slug = f"{wbo_id}+{supp_id}"
    # Use first 16 chars of a UUID5 to keep it short but collision-resistant
    return "merged_" + str(uuid.uuid5(uuid.NAMESPACE_OID, slug)).replace("-", "")[:20]


def pairing_display_name(pairing: MergedPairing) -> str:
    """Display name for a merged sample: the WBO's name for Case D and for a
    pair the user made (no key to name it by), the shared sample name for
    Case E, else MV<point> (layer)."""
    mk = pairing.match_key
    if pairing.case == "D" or pairing.manual:
        return pairing.wbo.sample_id
    if pairing.case == "E":
        return pairing.supplement.sample_id
    if mk.layer:
        return f"MV{mk.point} ({mk.layer})"
    return f"MV{mk.point}"


def rebuild_merged_rows(
    wbo_rows: list[dict],
    supplement_rows: list[dict],
    supplement_format: str = "",
) -> list[dict]:
    """Rebuild the scored row list for an approved pairing.

    Delegates to merge_sample_params so approval applies exactly the rules the
    proposal applied. It previously re-implemented the merge as a plain
    name-based gap fill, which silently dropped rule 1.3: a supplement
    grain-size row whose name differs from the WBO's (BW "Klei (<2 um)" against
    Analytico "Korrelgrootte < 2 um, gravimetrisch") was excluded by the merger
    and then included here, so two methods competed for one canonical and the
    values scored were not the values the merger decided on.

    Rows prefixed "__" are display-only aliases and meta rows; they are not
    scored. See pipeline/tests/test_merge_rules.py.
    """
    if wbo_rows and supplement_rows:
        merged, _overlaps = merge_sample_params(wbo_rows, supplement_rows, supplement_format)
    else:
        merged = list(wbo_rows or supplement_rows)
    return [r for r in merged if not (r.get("parameter") or "").startswith("__")]
