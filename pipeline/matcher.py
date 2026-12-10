"""
matcher.py
----------
Matches extracted soil sample parameters to required scoring columns and
converts values to canonical target units.

Architecture:
  1. Pre-match deduplication — resolve multi-row conflicts using priority rules
  2. Static alias lookup — the only way a name is matched
  3. Names the alias table doesn't know are reported as no_match, not scored
  4. Deterministic Python unit conversion — lookup table
  5. Grain-size fraction derivation — from range bins or cumulative passing values

No AI matching: every match must be explainable to a client, so a new name is
matched by adding it to data/rules/ (scripts/build_rules_db.py). The AI checks
may suggest a canonical name to the admin (pipeline/ai_crosscheck.py), but
nothing here calls Gemini.

Each input dict must have: 'parameter', 'value', 'unit'
Output is either:
  - diagnostic=False: wide single-row DataFrame (one column per canonical param)
  - diagnostic=True:  long DataFrame with one row per extracted parameter
"""

import os
import re
import logging

import pandas as pd

from pipeline.FeatureList import REQUIRED_COLS
from pipeline.matcher_config import (
    UNIT_CONVERSIONS, ALIAS_MAP, DEDUP_PRIORITY, LLM_SKIP_PREFIXES, LLM_SKIP_SUBSTRINGS, DERIVED_PARAMS,
    DS_BASIS_ORGANIC_PREFERENCE, DERIVED_ONLY_CANONICALS,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

# Target unit map — kept here as the single source of truth for target units
TARGET_UNITS: dict[str, str] = {
    "Zand (63um < fractie < 2mm)":           "% MD",
    "(250um < fractie < 2mm)":               "% MD",
    "(63um < fractie < 250um)":              "% MD",
    "Silt (2um < fractie < 63um)":           "% MD",
    "(20 < fractie < 63um)":                 "% MD",
    "Leemfractie (fractie < 10um)":          "% MD",
    "Lutum (fractie < 2um)":                 "% MD",
    "Leem (lutum+silt)":                     "% MD",
    "Korrelverdeling (D60/D10)":             "-",
    "Korrelverdeling (M50)":                 "um",
    "Gehalte organische koolstof (TOC)":     "%",
    "Gehalte organische stof":               "%",
    "Kalk (CaCO3)":                          "%",
    "pH-waarde":                             "pH",
    "Grof materiaal (fractie)":              "%",
    "Fosfor totaal (destructie)":            "mg P2O5/kg",   # FIX: was "mg P/kg" — DB thresholds are in P2O5
    "Fosfor beschikbaar":                    "mg P/kg",
    "Stikstof totaal (N-Kjeldahl)":          "mg N/kg",
    "Ammonium totaal":                       "mg NH4+/kg",
    "C/N verhouding":                        "-",
    "Zwavel totaal":                         "%",
    "Zwavel beschikbaar":                    "mg S/kg",
    "Wateroplosbare Zouten (chloride)":      "%",
    "CEC":                                   "mmol+/kg",
    "Kalium totaal":                         "mg K2O/kg",    # FIX: was "mmol+/kg" — DB thresholds are in K2O
    "Kalium beschikbaar":                    "mg K/kg",
    "Magnesium totaal":                      "mg/kg",        # FIX: was "mmol+/kg" — DB thresholds are in mg/kg
    "Magnesium beschikbaar":                 "mg Mg/kg",
    "Calcium totaal":                        "mmol+/kg",
    "Calcium beschikbaar":                   "mmol Ca/L",
    "Aluminium totaal":                      "mg Al/kg",
    "Natrium totaal":                        "mmol+/kg",
    "Zink totaal":                           "ug/kg",
    "Koper totaal":                          "ug/kg",
    "Gloeiverlies":                          "%",             # NEW: added for CBO_rules.db EigID=42
    "Minerale Delen < 16um":                 "% MD",          # NEW: added for CBO_rules.db EigID=43
    "CEC bezetting totaal":                  "%",
    "CEC bezetting calcium":                 "%",
    "CEC bezetting kalium":                  "%",
    "CEC bezetting magnesium":               "%",
    "Stikstof levering":                     "kg N/ha",
    "Fosfor voorraad":                       "mg P2O5/kg",
    "Natrium beschikbaar":                   "mg Na/kg",
    "Zink beschikbaar":                      "ug/kg",
    "Koper beschikbaar":                     "ug/kg",
    "Zandgehalte (% ds)":                    "% DS",
    "Siltgehalte (% ds)":                    "% DS",
    "Lutumgehalte (% ds)":                   "% DS",
    "Leemfractie lutum+silt (% ds)":         "% DS",
    "Fractie 63-250um (% ds)":               "% DS",
    "Fractie 250um-2mm (% ds)":              "% DS",
    "Organische stof + lutum (% ds)":        "% DS",
    "Minerale Delen < 2um":                  "% MD",
    "Minerale Delen < 63um":                 "% MD",
    "Minerale Delen < 250um":                "% MD",
    "Kalium totaal (destructie)":            "mg/kg",
    "Magnesium totaal (destructie)":         "mg/kg",
    "Calcium totaal (destructie)":           "mg/kg",
    "Natrium totaal (destructie)":           "mg/kg",
}

# Parameters where /ha units cannot be converted without bulk density + depth
_DROP_IF_PER_HA: set[str] = {
    "Zwavel beschikbaar", "Zwavel totaal",
    "Fosfor beschikbaar", "Fosfor totaal (destructie)",
    "Kalium beschikbaar", "Kalium totaal",
    "Calcium beschikbaar", "Calcium totaal",
    "Magnesium beschikbaar", "Magnesium totaal",
    "Natrium totaal", "Stikstof totaal (N-Kjeldahl)",
    "Fosfor voorraad", "Natrium beschikbaar",
    "Zink beschikbaar", "Koper beschikbaar",
    "Kalium totaal (destructie)", "Magnesium totaal (destructie)",
    "Calcium totaal (destructie)", "Natrium totaal (destructie)",
}

# Parameters that are not in REQUIRED_COLS but should be kept in scored_result
# for downstream calculations (e.g. bulk-density normalisation).
# They appear in diagnostic output with status="sidecar" and are excluded from
# the scoring_df columns, but accessible via the full scored_result dict.
_SIDECAR_PARAMS: set[str] = {
    "Droge stof",   # dry matter %; needed for /ha conversions and moisture calcs
    "Gloeirest",    # ignition residue %; Gloeiverlies = 100 - it when not reported
}

# ── Grain-size fraction parameters ────────────────────────────────────────
#
# Set of canonical names that represent grain-size fractions.  Used for:
#   - NEN method protection (Step 5c): gravimetric/Stokes Lutum must not be
#     overwritten by laser-diffraction values from the cumulative series.
#   - Priority 3 DS-basis handling: these fractions are kept on their source
#     basis (no DS→MD conversion applied).
#   - Tracking which fractions were derived from the _md cumulative series
#     (md_derived_fractions set) for diagnostic output.
#
# NOTE: MD-series fractions are NOT converted to total-sample basis.  The
# CBC scoring thresholds (CBO_rules.db) expect grain-size fractions on
# mineral-fraction (MD) basis, which is the NEN standard.  MD-series values
# are used as-is after cumulative subtraction.
_GRAIN_SIZE_FRACTION_PARAMS: set[str] = {
    "Zand (63um < fractie < 2mm)",
    "(250um < fractie < 2mm)",
    "(63um < fractie < 250um)",
    "Silt (2um < fractie < 63um)",
    "(20 < fractie < 63um)",
    "Leemfractie (fractie < 10um)",
    "Lutum (fractie < 2um)",
    "Leem (lutum+silt)",
    "Minerale Delen < 16um",
}

# Keywords in extracted parameter names that indicate a NEN 5753 prescribed
# method (sedimentation/gravimetric).  When a grain-size fraction is set via
# one of these methods, it should NOT be overwritten by a laser-diffraction
# value from the MD cumulative series.  NEN 5753 considers sedimentation
# more accurate than laser diffraction for the <2µm fraction.
_NEN_METHOD_KEYWORDS: tuple[str, ...] = (
    "gravimetrisch", "stokes", "sedimentatie", "pipet",
)

# Unit-string indicators that a value is already on mineral-fraction (MD)
# basis rather than dry-solids (DS) — used both to reroute cumulative bins
# to their _md variants and to guard DS-only backfill logic.
_MD_INDICATORS: tuple[str, ...] = ("min. delen", "min delen", "minerale delen", "m/m md", "% md")


def _has_md_unit(unit) -> bool:
    """True when the unit string says the value is on mineral-delen basis."""
    return any(ind in str(unit or "").lower().strip() for ind in _MD_INDICATORS)


def _is_pretreated_method(parameter_name) -> bool:
    """True when the parameter name names a NEN 5753 pretreated method.

    NEN 5753 prescribes pretreatment with H2O2 and HCl before sedimentation,
    which destroys the organic matter and the carbonate. The result is therefore
    already expressed against the mineral fraction even though labs print it
    with a dry-solids unit such as "% (m/m) ds".
    """
    return any(kw in str(parameter_name or "").lower() for kw in _NEN_METHOD_KEYWORDS)


def measurement_basis(parameter_name, unit) -> str:
    """Return "md" or "ds" for a grain-size measurement.

    Only the unit is authoritative. The analysis method is deliberately NOT used
    as a basis signal: although NEN 5753 pretreatment destroys the organic matter
    and carbonate, labs back-calculate and report the result on whichever basis
    they state. Eurofins Omegam prints its pipet < 16 um row underneath the
    header "Fracties t.o.v. droge stof:", i.e. a pretreated method reported on
    dry solids. `_is_pretreated_method` remains in use for NEN method protection,
    which is a separate concern: it decides which value wins, not which basis it
    is on.
    """
    return "md" if _has_md_unit(unit) else "ds"


def mineral_fraction_pct(
    scored_result: dict,
    cum_bin_values: dict | None = None,
    sample_id: str = "",
) -> tuple[float | None, str]:
    """Minerale delen < 2 mm as a percentage of droge stof.

    This is the yellow box as a share of the outer box in the DS/MD diagram:

        minerale delen < 2mm = droge stof
                             - organische stof
                             - kalk (CaCO3)
                             - minerale delen > 2mm

    Returns (percentage, provenance); the percentage is None when no defensible
    estimate exists, in which case no basis conversion should be applied.

    Two physical bounds constrain the answer whenever a DS-basis < 2 mm
    cumulative bin is present:

        md <= cum2mm        the mineral < 2 mm material is a subset of all
                            material passing 2 mm
        md >= finest        any DS-basis fraction finer than 2 mm is itself a
                            subset of the mineral fraction

    Validated across lab reports, the bare component formula
    (100 - OS - kalk - grof) lands outside that interval on 65 of 80 samples,
    almost always too high, because the mineral > 2 mm term is rarely reported
    and silently defaults to zero. The component formula is therefore evaluated
    using cum2mm to supply the coarse term and then clamped into the interval,
    which keeps the diagram's definition where the data supports it and never
    yields a fraction above 100%.

    Bodemvreemd (puin, afval) is not subtracted: it is scored separately and is
    anthropogenic rather than part of the natural mineral skeleton.
    """
    cum_bin_values = cum_bin_values or {}
    ostof = scored_result.get("Gehalte organische stof")
    parts: list[str] = []

    if ostof is None:
        toc = scored_result.get("Gehalte organische koolstof (TOC)")
        if toc is not None:
            ostof = toc * 1.724
            parts.append(f"OS={ostof:.2f}(TOC {toc:.2f}x1.724)")
    else:
        parts.append(f"OS={ostof:.2f}")
    if ostof is None:
        return None, "organische stof and TOC both unavailable"

    kalk = scored_result.get("Kalk (CaCO3)")
    parts.append(f"CaCO3={kalk:.2f}" if kalk is not None else "CaCO3=0(n.r.)")
    kalk = kalk or 0.0

    cum2mm = cum_bin_values.get("raw_cum_2000um")
    if cum2mm is not None and 0.0 < cum2mm <= 100.0:
        base, coarse_note = cum2mm, f"cum2mm={cum2mm:.2f}"
    else:
        grof = scored_result.get("Grof materiaal (fractie)")
        base = 100.0 - (grof or 0.0)
        coarse_note = f"grof={grof:.2f}" if grof is not None else "grof=0(n.r.)"

    pct = base - ostof - kalk
    provenance = f"{coarse_note}-" + "-".join(parts)

    # Clamp into the interval the measured fractions permit.
    finer = [
        v for k, v in cum_bin_values.items()
        if k in _CUM_BIN_SIZE_UM and _CUM_BIN_SIZE_UM[k] < 2000.0 and v is not None
    ]
    lower = max(finer) if finer else None
    upper = cum2mm if cum2mm is not None else 100.0

    if lower is not None and pct < lower:
        logger.warning(
            f"[{sample_id}] Mineral fraction {pct:.2f}% [{provenance}] is below the "
            f"finest measured DS fraction ({lower:.2f}%), which it must contain. "
            f"Clamped to {lower:.2f}%."
        )
        pct, provenance = lower, f"{provenance} -> clamped up to finest DS fraction {lower:.2f}"
    if pct > upper:
        logger.warning(
            f"[{sample_id}] Mineral fraction {pct:.2f}% [{provenance}] exceeds the "
            f"material passing 2 mm ({upper:.2f}%). Clamped to {upper:.2f}%."
        )
        pct, provenance = upper, f"{provenance} -> clamped down to {upper:.2f}"

    if pct <= 0.0:
        logger.warning(
            f"[{sample_id}] Mineral fraction <= 0 ({pct:.2f}%) [{provenance}]. "
            f"No basis conversion applied."
        )
        return None, f"{provenance} = {pct:.2f}% (not positive)"
    return pct, provenance


def ds_organic_order(term: str | None = None) -> tuple[str, ...]:
    """Organic-term preference for ds_basis_factor.

    `term` ("gloeiverlies" or "organische stof"), else the CBC_DS_ORGANIC_TERM
    environment variable, puts that canonical first; otherwise the configured
    DS_BASIS_ORGANIC_PREFERENCE applies.
    """
    term = (term or os.environ.get("CBC_DS_ORGANIC_TERM") or "").strip().lower()
    first = {"gloeiverlies": "Gloeiverlies", "organische stof": "Gehalte organische stof"}.get(term)
    if first is None:
        return DS_BASIS_ORGANIC_PREFERENCE
    return (first,) + tuple(c for c in DS_BASIS_ORGANIC_PREFERENCE if c != first)


def ds_basis_factor(
    scored_result: dict,
    organic_order: tuple[str, ...] = DS_BASIS_ORGANIC_PREFERENCE,
) -> tuple[float | None, str]:
    """CBC MD -> DS factor: the mineral share of the dry solids,

        L = 1 - organic - kalk - grof        (as fractions)

    with the organic term taken from the first canonical in `organic_order`
    that is present (gloeiverlies, else organische stof), then TOC x 1.724.

    This is a different quantity from the grain-size DS -> MD denominator
    (raw_cum_2000um, see Priority 3) and from mineral_fraction_pct: it is only
    used to put MD-basis fractions on CBC DS basis. Returns (L, provenance);
    L is None when no organic term exists or L falls outside (0, 1].
    """
    organic, label = None, ""
    for canon in organic_order:
        if scored_result.get(canon) is not None:
            organic = scored_result[canon]
            label = "gloeiverlies" if canon == "Gloeiverlies" else "OS"
            label = f"{label}={organic:.2f}"
            break
    if organic is None and scored_result.get("Gehalte organische koolstof (TOC)") is not None:
        toc = scored_result["Gehalte organische koolstof (TOC)"]
        organic, label = toc * 1.724, f"OS={toc * 1.724:.2f}(TOC {toc:.2f}x1.724)"
    if organic is None:
        return None, "gloeiverlies, organische stof and TOC all unavailable"

    kalk = scored_result.get("Kalk (CaCO3)")
    grof = scored_result.get("Grof materiaal (fractie)")
    factor = (100.0 - organic - (kalk or 0.0) - (grof or 0.0)) / 100.0
    provenance = (
        f"L = 1 - {label} - "
        + (f"CaCO3={kalk:.2f}" if kalk is not None else "CaCO3=0(n.r.)") + " - "
        + (f"grof={grof:.2f}" if grof is not None else "grof=0(n.r.)")
        + f" = {factor:.4f}"
    )
    if not 0.0 < factor <= 1.0:
        return None, f"{provenance} (outside 0-1)"
    return factor, provenance


# A lab's DS series leaves gravel out when its "< 2 mm" (% DS) is within this
# many points of 100 - organic - kalk (Nijmegen: within 1.2). Step 5c3/4.
DS_SERIES_GRAVEL_TOLERANCE = 1.5

# DS canonical -> (MD canonical, DS cumulative bins (upper, lower)) for Step 5c3/4.
_DS_BASIS_FRACTIONS: dict[str, tuple[str, tuple[str, str | None]]] = {
    "Zandgehalte (% ds)":       ("Zand (63um < fractie < 2mm)", ("raw_cum_2000um", "raw_cum_63um")),
    "Siltgehalte (% ds)":       ("Silt (2um < fractie < 63um)", ("raw_cum_63um", "raw_cum_2um")),
    "Lutumgehalte (% ds)":      ("Lutum (fractie < 2um)",       ("raw_cum_2um", None)),
    "Fractie 63-250um (% ds)":  ("(63um < fractie < 250um)",    ("raw_cum_250um", "raw_cum_63um")),
    "Fractie 250um-2mm (% ds)": ("(250um < fractie < 2mm)",     ("raw_cum_2000um", "raw_cum_250um")),
}

# MD canonical -> cumulative bin, for the "Minerale Delen < x" fractions.
_MD_CUMULATIVE_FRACTIONS: dict[str, str] = {
    "Minerale Delen < 2um":   "raw_cum_2um",
    "Minerale Delen < 63um":  "raw_cum_63um",
    "Minerale Delen < 250um": "raw_cum_250um",
}


def convert_grain_size_basis(value: float, mineral_fraction_pct: float, *, to: str) -> float:
    """Re-express a grain-size percentage between the two bases.

    `mineral_fraction_pct` is minerale delen < 2 mm as a percentage of droge
    stof, i.e. the yellow box as a share of the outer box in the DS/MD diagram.

        value_md = value_ds / (mineral_fraction_pct / 100)
        value_ds = value_md * (mineral_fraction_pct / 100)

    Raises ValueError for a non-positive fraction, which carries no meaning.
    """
    if mineral_fraction_pct is None or mineral_fraction_pct <= 0.0:
        raise ValueError(f"mineral fraction must be > 0, got {mineral_fraction_pct!r}")
    factor = mineral_fraction_pct / 100.0
    if to == "md":
        return value / factor
    if to == "ds":
        return value * factor
    raise ValueError(f"basis must be 'md' or 'ds', got {to!r}")


# ── Grain size configuration ──────────────────────────────────────────────

RAW_RANGE_CANONICAL = "raw_range"
RAW_CUM_CANONICAL   = "raw_cum"

ALL_RAW_BINS: list[str] = [
    "raw_range_0-2um",
    "raw_range_2-16um",
    "raw_range_16-50um",
    "raw_range_50-63um",
    "raw_range_63-125um",
    "raw_range_125-180um",
    "raw_range_180-250um",
    "raw_range_250-355um",
    "raw_range_355-500um",
    "raw_range_500-1000um",
    "raw_range_1000-2000um",
]

ALL_RAW_CUM_BINS: list[str] = [
    "raw_cum_2000um",
    "raw_cum_1000um",
    "raw_cum_500um",
    "raw_cum_250um",
    "raw_cum_125um",
    "raw_cum_63um",
    "raw_cum_50um",
    "raw_cum_32um",
    "raw_cum_16um",
    "raw_cum_8um",
    "raw_cum_2um",
]

# Mineral-fraction basis bins (_md = "minerale delen").
# These are produced when Aquon (and similar labs) report cumulative passing
# values expressed as % of the mineral fraction rather than % of dry weight.
# Grain-size derivation uses this series as primary input; the plain
# ALL_RAW_CUM_BINS series is used only as fallback when no _md values exist.
ALL_RAW_CUM_BINS_MD: list[str] = [
    "raw_cum_2000um_md",
    "raw_cum_1000um_md",
    "raw_cum_500um_md",
    "raw_cum_250um_md",
    "raw_cum_125um_md",
    "raw_cum_63um_md",
    "raw_cum_50um_md",
    "raw_cum_32um_md",
    "raw_cum_16um_md",
    "raw_cum_8um_md",
    "raw_cum_2um_md",
]

_CUM_BIN_SIZE_UM: dict[str, float] = {
    "raw_cum_2000um": 2000.0,
    "raw_cum_1000um": 1000.0,
    "raw_cum_500um":   500.0,
    "raw_cum_250um":   250.0,
    "raw_cum_125um":   125.0,
    "raw_cum_63um":     63.0,
    "raw_cum_50um":     50.0,
    "raw_cum_32um":     32.0,
    "raw_cum_16um":     16.0,
    "raw_cum_8um":       8.0,
    "raw_cum_2um":       2.0,
}

# Same size-to-float map for the _md series (strip suffix for lookup).
_CUM_BIN_SIZE_UM_MD: dict[str, float] = {
    "raw_cum_2000um_md": 2000.0,
    "raw_cum_1000um_md": 1000.0,
    "raw_cum_500um_md":   500.0,
    "raw_cum_250um_md":   250.0,
    "raw_cum_125um_md":   125.0,
    "raw_cum_63um_md":     63.0,
    "raw_cum_50um_md":     50.0,
    "raw_cum_32um_md":     32.0,
    "raw_cum_16um_md":     16.0,
    "raw_cum_8um_md":       8.0,
    "raw_cum_2um_md":       2.0,
}

RANGE_FRACTIONS: dict[str, list[str]] = {
    "Lutum (fractie < 2um)": [
        "raw_range_0-2um",
    ],
    "Slib (fractie < 16um)": [
        "raw_range_0-2um", "raw_range_2-16um",
    ],
    "Silt (2um < fractie < 63um)": [
        "raw_range_2-16um", "raw_range_16-50um", "raw_range_50-63um",
    ],
    "Zand (63um < fractie < 2mm)": [
        "raw_range_63-125um", "raw_range_125-180um", "raw_range_180-250um",
        "raw_range_250-355um", "raw_range_355-500um", "raw_range_500-1000um",
        "raw_range_1000-2000um",
    ],
    "(250um < fractie < 2mm)": [
        "raw_range_250-355um", "raw_range_355-500um",
        "raw_range_500-1000um", "raw_range_1000-2000um",
    ],
    "(63um < fractie < 250um)": [
        "raw_range_63-125um", "raw_range_125-180um", "raw_range_180-250um",
    ],
    "(20 < fractie < 63um)": [
        "raw_range_16-50um", "raw_range_50-63um",
    ],
    "Leemfractie (fractie < 10um)": [
        "raw_range_0-2um", "raw_range_2-16um",
    ],
    "Leem (lutum+silt)": [
        "raw_range_0-2um", "raw_range_2-16um",
        "raw_range_16-50um", "raw_range_50-63um",
    ],
}

RANGE_FRACTION_NOTES: dict[str, str] = {
    "(20 < fractie < 63um)":    "APPROX: no 20µm sieve — using 16µm bin boundary as proxy for lower limit",
    "Leemfractie (fractie < 10um)": "APPROX: no 10µm sieve — using sum of bins <16µm as proxy for <10µm",
}

# ── Direct cumulative subtraction definitions ────────────────────────────
#
# Fallback for when fine-grained range bins can't be synthesised (e.g.
# reports with standard cumulative thresholds but no 180/355 µm sieves).
#
# Each entry: canonical fraction → (upper_threshold_um, lower_threshold_um)
# Result = cum(upper) - cum(lower), matching the notebook's approach.
# For Lutum and Leem the lower bound is 0 (implicit 0% passing at 0 µm),
# so they are just the cumulative value at the upper threshold.

CUMULATIVE_DIRECT_FRACTIONS: dict[str, tuple[float, float]] = {
    "Lutum (fractie < 2um)":        (2.0, 0.0),       # = cum(<2)
    "Silt (2um < fractie < 63um)":  (63.0, 2.0),      # = cum(<63) - cum(<2)
    "Zand (63um < fractie < 2mm)":  (2000.0, 63.0),   # = cum(<2000) - cum(<63)
    "(250um < fractie < 2mm)":      (2000.0, 250.0),   # = cum(<2000) - cum(<250)
    "(63um < fractie < 250um)":     (250.0, 63.0),     # = cum(<250) - cum(<63)
    "(20 < fractie < 63um)":        (63.0, 16.0),      # APPROX: using 16µm as proxy for 20µm
    "Leemfractie (fractie < 10um)": (16.0, 0.0),       # APPROX: using <16µm as proxy for <10µm
    "Leem (lutum+silt)":            (63.0, 0.0),       # = cum(<63)
}


# ── Deterministic unit conversion ─────────────────────────────────────────

def _normalise_unit(unit) -> str:
    """Normalise a unit string for lookup in the conversion table."""
    if not isinstance(unit, str):
        unit = str(unit) if unit is not None and unit == unit else ""
    return unit.lower().strip().replace("μ", "u").replace("µ", "u")

def _conversion_note(canonical: str, source_unit: str, raw_value: float,
                     converted_value: float, converted_unit: str) -> str:
    """The arithmetic behind a conversion whose UNIT_CONVERSIONS entry carries a
    "note" (e.g. mmol+/kg → mg by molar mass), so the output can state it."""
    conv = UNIT_CONVERSIONS.get((canonical, _normalise_unit(source_unit)))
    if not conv or "note" not in conv:
        return ""
    return (f"{raw_value:g} {source_unit} × {conv['factor']:.4g} = "
            f"{converted_value:.4g} {converted_unit} ({conv['note']})")


def _convert_value(
    canonical: str,
    raw_value: float,
    source_unit: str,
    transform: str | None = None,
) -> tuple[float | None, str | None, str]:
    """
    Convert a raw numeric value to the canonical target unit using the
    deterministic conversion table.

    Returns (converted_value, target_unit, status).
    Status is one of: "ok", "identity", "unit_not_in_registry", "dropped_per_ha".
    """
    target_unit = TARGET_UNITS.get(canonical, "")
    norm_source = _normalise_unit(source_unit)
    norm_target = _normalise_unit(target_unit)

    # Apply transform (e.g. Gloeirest complement)
    if transform == "complement":
        raw_value = 100.0 - raw_value

    # Anorganisch koolstof reported as elemental C → CaCO3 stoichiometric conversion
    # CaCO3 molar mass / C atomic mass = 100.09 / 12.011 ≈ 8.33
    if transform == "c_to_caco3":
        raw_value = raw_value * (100.09 / 12.011)

    # Check for /ha drop
    if "/ha" in norm_source and canonical in _DROP_IF_PER_HA:
        return None, None, "dropped_per_ha"

    # Identity short-circuit: source unit already matches target
    if norm_source == norm_target:
        return raw_value, target_unit, "identity"

    # Also check without element symbols for identity (e.g. "mg p/kg" vs "mg p/kg")
    # Strip element-specific parts for a looser identity check
    if norm_source and norm_target:
        # Common case: "mg/kg" matches "mg p/kg" target — not identity, need lookup
        pass

    # Lookup in conversion table
    conv = UNIT_CONVERSIONS.get((canonical, norm_source))
    if conv is None:
        # Try without element symbol variations
        # e.g. "mg p/kg" → try "mg/kg" as well
        stripped_source = re.sub(r'\b[a-z]{1,2}/', '/', norm_source)  # "mg p/kg" → "mg /kg"
        stripped_source = re.sub(r'\s+', '', stripped_source)
        conv = UNIT_CONVERSIONS.get((canonical, stripped_source))

    if conv is None:
        return raw_value, source_unit, "unit_not_in_registry"

    factor = conv["factor"]
    if factor is None:
        return raw_value, source_unit, "unit_not_in_registry"

    converted = raw_value * factor
    return converted, conv["target"], "ok"


# ── Pre-match deduplication ───────────────────────────────────────────────

def _deduplicate_extracted(extracted: list[dict]) -> list[dict]:
    """
    Remove multi-row conflicts before matching. When multiple extracted
    parameters would map to the same canonical (based on alias map or
    dedup priority rules), keep only the highest-priority one.

    Returns a filtered copy of the extracted list.
    """
    # Build reverse lookup: canonical → list of (index, extracted_dict, priority)
    canonical_candidates: dict[str, list[tuple[int, dict, int]]] = {}

    for idx, e in enumerate(extracted):
        param_name = e.get("parameter", "").strip()
        param_lower = param_name.lower()
        unit_lower = _normalise_unit(e.get("unit", ""))

        # Check alias map to determine which canonical this might target
        alias_info = ALIAS_MAP.get(param_lower)
        if alias_info is None:
            continue  # no alias → can't pre-dedup, let LLM handle it

        canonical = alias_info["canonical"]
        if canonical not in DEDUP_PRIORITY:
            continue  # no dedup rules for this canonical

        # Determine priority from rules
        priority = 99
        rules = DEDUP_PRIORITY[canonical]
        # Check against both the parameter name and the unit
        combined = f"{param_lower} {unit_lower}"
        for pattern, prio in rules:
            if pattern in combined:
                priority = min(priority, prio)
                break

        if canonical not in canonical_candidates:
            canonical_candidates[canonical] = []
        canonical_candidates[canonical].append((idx, e, priority))

    # Determine which indices to drop
    drop_indices: set[int] = set()
    for canonical, candidates in canonical_candidates.items():
        if len(candidates) <= 1:
            continue

        # Sort by priority (lowest = best), then by original order
        candidates.sort(key=lambda x: (x[2], x[0]))
        best_priority = candidates[0][2]

        # Drop all candidates that aren't the best priority
        for idx, e, prio in candidates[1:]:
            if prio > best_priority:
                logger.info(
                    f"Dedup: dropping '{e.get('parameter', '')}' (priority {prio}) "
                    f"in favour of '{candidates[0][1].get('parameter', '')}' "
                    f"(priority {best_priority}) for canonical '{canonical}'."
                )
                drop_indices.add(idx)

    if drop_indices:
        return [e for idx, e in enumerate(extracted) if idx not in drop_indices]
    return extracted


# ── LLM skip check ───────────────────────────────────────────────────────

def _is_llm_skip(param_name: str) -> bool:
    """Return True if this parameter is known to be outside REQUIRED_COLS
    (reported as skipped_known_irrelevant rather than no_match)."""
    p = param_name.lower().strip()
    if p.startswith(LLM_SKIP_PREFIXES):
        return True
    return any(sub in p for sub in LLM_SKIP_SUBSTRINGS)


# ── Static alias matching ─────────────────────────────────────────────────

def _try_alias_match(param_name: str) -> dict | None:
    """
    Look up an extracted parameter name in the static alias map.
    Returns the alias info dict if found, None otherwise.
    """
    param_lower = param_name.lower().strip()

    # Exact match
    if param_lower in ALIAS_MAP:
        return ALIAS_MAP[param_lower]

    return None


# ── Grain size fraction computation ───────────────────────────────────────

def _compute_grain_fractions(
    bin_values: dict[str, float],
    sample_id: str,
    diagnostic_rows: list,
    bin_details: dict[str, str] | None = None,
) -> dict[str, float]:
    """Compute derived grain-size fractions by summing constituent range bins."""
    derived: dict[str, float] = {}

    for fraction_name, bins in RANGE_FRACTIONS.items():
        if fraction_name not in REQUIRED_COLS:
            continue

        available = [b for b in bins if b in bin_values]
        if not available:
            continue

        summed = sum(bin_values[b] for b in available)
        derived[fraction_name] = round(summed, 6)

        missing = set(bins) - set(available)
        if missing:
            logger.warning(
                f"[{sample_id}] '{fraction_name}': missing bins {missing} "
                f"— partial sum used ({len(available)}/{len(bins)} bins)."
            )

        # Build compact detail: "sum(2-16µm=9.0, 16-50µm=13.2) = 29.0"
        def _short_bin(b):
            m = re.match(r"raw_range_(\d+)-(\d+)um$", b)
            return f"{m.group(1)}-{m.group(2)}µm" if m else b

        if bin_details:
            parts = [f"{_short_bin(b)}={bin_details.get(b, f'{bin_values[b]:.1f}')}" for b in available]
        else:
            parts = [f"{_short_bin(b)}={bin_values[b]:.1f}" for b in available]
        detail = f"sum({', '.join(parts)}) = {summed:.1f}"
        if missing:
            detail += f"  [partial: {len(available)}/{len(bins)} bins]"
        is_size_proxy = fraction_name in RANGE_FRACTION_NOTES
        if is_size_proxy:
            detail += f" | {RANGE_FRACTION_NOTES[fraction_name]}"

        _add_row(
            diagnostic_rows,
            sample_id=sample_id,
            extracted_parameter=f"[computed] {fraction_name}",
            extracted_value=str(summed),
            extracted_unit="%",
            canonical_parameter=fraction_name,
            converted_value=summed,
            converted_unit="%",
            confidence=0.75 if is_size_proxy else 1.0,
            status="size_proxy" if is_size_proxy else "ok",
            conversion_source="grain_size_computed",
            calculation_detail=detail,
        )

    return derived


def _compute_grain_fractions_from_cumulative(
    cum_bin_values: dict[str, float],
    sample_id: str,
    diagnostic_rows: list,
    already_scored: set[str],
    bin_size_map: dict[str, float] | None = None,
    source_label: str = "cum_grain_size_computed",
) -> dict[str, float]:
    """
    Derive grain-size fractions from cumulative passing values.

    Parameters
    ----------
    cum_bin_values : dict
        Map of bin name → cumulative passing value (%).
    bin_size_map : dict | None
        Map of bin name → threshold size in µm. Defaults to _CUM_BIN_SIZE_UM
        (total dry-weight basis). Pass _CUM_BIN_SIZE_UM_MD for the
        mineral-fraction (_md) series.
    source_label : str
        Label written to conversion_source in diagnostic rows. Use
        "cum_grain_size_computed_md" for the mineral-fraction series so the
        two series are distinguishable in output.

    Two-stage approach:
      1. Synthesise fine-grained range bins (for reports with 180/355 µm sieves)
         and sum them via RANGE_FRACTIONS — same as before.
      2. Direct subtraction fallback — for any fraction still missing, compute
         it as cum(upper) - cum(lower) using CUMULATIVE_DIRECT_FRACTIONS.
         This matches the notebook's simple approach and handles reports that
         only have standard cumulative thresholds (2, 16, 32, 50, 63, 125,
         250, 500, 1000, 2000 µm).
    """
    if bin_size_map is None:
        bin_size_map = _CUM_BIN_SIZE_UM

    cum_by_size: dict[float, float] = {
        bin_size_map[name]: val
        for name, val in cum_bin_values.items()
        if name in bin_size_map
    }

    # ── Stage 1: Synthesise range bins (existing logic) ──────────────────
    synthetic_range_bins: dict[str, float] = {}
    synthetic_range_bin_details: dict[str, str] = {}

    for bin_name in ALL_RAW_BINS:
        m = re.match(r"raw_range_(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)um$", bin_name)
        if not m:
            continue
        lo_um = float(m.group(1))
        hi_um = float(m.group(2))

        cum_hi = cum_by_size.get(hi_um)
        cum_lo = cum_by_size.get(lo_um)

        if cum_hi is None or cum_lo is None:
            continue

        diff = cum_hi - cum_lo
        if diff < 0:
            logger.warning(
                f"[{sample_id}] Cumulative inversion for '{bin_name}': "
                f"cum({hi_um}µm)={cum_hi} < cum({lo_um}µm)={cum_lo}. Clamping to 0."
            )
            diff = 0.0

        synthetic_range_bins[bin_name] = round(diff, 6)
        synthetic_range_bin_details[bin_name] = f"{diff:.1f}"

    # Derive fractions from synthetic bins (may be partial)
    derived: dict[str, float] = {}

    if synthetic_range_bins:
        temp_diag: list[dict] = []
        bin_derived = _compute_grain_fractions(
            synthetic_range_bins, sample_id, temp_diag, bin_details=synthetic_range_bin_details
        )

        for row in temp_diag:
            row["conversion_source"] = source_label
            if row["canonical_parameter"] not in already_scored:
                diagnostic_rows.append(row)

        for k, v in bin_derived.items():
            if k not in already_scored:
                bins_needed = RANGE_FRACTIONS.get(k, [])
                bins_available = [b for b in bins_needed if b in synthetic_range_bins]
                complete = len(bins_available) == len(bins_needed)
                if complete:
                    # All range bins present — commit and lock so Stage 2 skips.
                    derived[k] = v
                    already_scored.add(k)
                else:
                    # Partial bin sum — do NOT commit and do NOT lock.
                    # Stage 2 (CUMULATIVE_DIRECT_FRACTIONS endpoint subtraction) will
                    # produce the correct value using whichever cumulative endpoints are
                    # available (e.g. cum(2000) - cum(63) for Zand).  Committing a
                    # partial sum here would systematically undercount fractions whose
                    # intermediate sieves (180, 355 µm) are absent from the report.
                    logger.info(
                        f"[{sample_id}] '{k}': synthetic bin sum is partial "
                        f"({len(bins_available)}/{len(bins_needed)} bins) — "
                        f"skipping partial result, Stage 2 will attempt direct subtraction."
                    )

    # ── Stage 2: Direct subtraction fallback ─────────────────────────────
    direct_source = source_label.replace("grain_size_computed", "direct_subtraction")

    for fraction_name, (upper_um, lower_um) in CUMULATIVE_DIRECT_FRACTIONS.items():
        if fraction_name not in REQUIRED_COLS:
            continue
        # already_scored now includes Stage 1 results from this call, so this
        # guard correctly blocks duplicates within the same series call as well
        # as fractions locked by higher-priority calls (range bins, _md series).
        if fraction_name in already_scored:
            continue

        cum_upper = cum_by_size.get(upper_um)
        # Lower bound of 0.0 means "use 0" (implicit: 0% passing at 0 µm)
        cum_lower = 0.0 if lower_um == 0.0 else cum_by_size.get(lower_um)

        if cum_upper is None or cum_lower is None:
            continue

        diff = cum_upper - cum_lower
        if diff < 0:
            logger.warning(
                f"[{sample_id}] Cumulative inversion for '{fraction_name}': "
                f"cum({upper_um}µm)={cum_upper} < cum({lower_um}µm)={cum_lower}. "
                f"Clamping to 0."
            )
            diff = 0.0

        value = round(diff, 6)
        derived[fraction_name] = value
        # Lock immediately so later priority stages cannot overwrite.
        already_scored.add(fraction_name)

        # Build detail string
        if lower_um == 0.0:
            detail = f"cum(<{upper_um:.0f}µm) = {cum_upper:.1f}"
        else:
            detail = f"cum(<{upper_um:.0f}µm) - cum(<{lower_um:.0f}µm) = {cum_upper:.1f} - {cum_lower:.1f} = {diff:.1f}"
        note = RANGE_FRACTION_NOTES.get(fraction_name)
        is_size_proxy = note is not None
        if note:
            detail += f" | {note}"

        _add_row(
            diagnostic_rows,
            sample_id=sample_id,
            extracted_parameter=f"[computed] {fraction_name}",
            extracted_value=str(value),
            extracted_unit="%",
            canonical_parameter=fraction_name,
            converted_value=value,
            converted_unit="%",
            confidence=0.75 if is_size_proxy else 1.0,
            status="size_proxy" if is_size_proxy else "ok",
            conversion_source=direct_source,
            calculation_detail=detail,
        )

    return derived


# ── Public interface ──────────────────────────────────────────────────────

def match_parameters(
    extracted: list[dict],
    min_confidence: float = 0.7,
    diagnostic: bool = False,
    ds_organic_term: str | None = None,
    corrections: dict[str, float] | None = None,
) -> pd.DataFrame:
    """
    Match extracted soil parameters to canonical scoring columns and convert
    values to target units.

    Pipeline:
      1. Deduplicate multi-row conflicts (priority rules)
      2. Static alias lookup
      3. Unknown names reported as no_match
      4. Deterministic unit conversion (Python lookup table)
      5. Grain-size fraction derivation (range bins + cumulative)

    Parameters
    ----------
    extracted : list of dict
        Each dict must have keys: 'parameter', 'value', 'unit'.
        Optionally include 'sample_id' for diagnostic output.
    min_confidence : float
        Matches below this threshold are dropped.
    diagnostic : bool
        If True, returns (diagnostic_df, scoring_df).
    ds_organic_term : str, optional
        "gloeiverlies" or "organische stof": which organic term the DS-basis
        factor prefers for this report (see ds_organic_order).
    corrections : dict, optional
        Canonical -> value a user corrected for this sample. Applied after the
        lab values are assigned and again after grain-size derivation, so
        values derived from a corrected one use it; the corrected value is
        what is scored. Each gets a "user_correction" diagnostic row.

    Notes
    -----
    Sidecar parameters (see _SIDECAR_PARAMS) are stored in scored_result and
    appear in diagnostic output with status="sidecar", but are NOT included in
    scoring_df columns. Retrieve them from the diagnostic_df or by calling with
    diagnostic=True when downstream calculations require them (e.g. Droge stof
    for moisture / bulk-density normalisation).
    """

    if not extracted:
        logger.warning("No extracted parameters provided.")
        empty_scoring = pd.DataFrame([{col: -1 for col in REQUIRED_COLS}])
        empty_scoring.index = ["Value"]
        empty_scoring.columns.name = "Parameter"
        if diagnostic:
            return pd.DataFrame(columns=[
                "sample_id", "extracted_parameter", "extracted_value",
                "extracted_unit", "canonical_parameter", "converted_value",
                "converted_unit", "confidence", "status", "conversion_source",
                "calculation_detail",
            ]), empty_scoring
        return empty_scoring

    # ── Step 1: Deduplicate ───────────────────────────────────────────────
    deduped = _deduplicate_extracted(extracted)
    if len(deduped) < len(extracted):
        logger.info(f"Deduplication removed {len(extracted) - len(deduped)} rows.")

    # ── Step 2: Alias matching ────────────────────────────────────────────
    alias_matched: list[dict] = []     # resolved by alias
    unresolved: list[dict] = []        # name not in the alias table
    skipped_llm: list[dict] = []       # known-irrelevant

    # Initialised here (not in Step 4) so skipped-LLM rows can be recorded
    diagnostic_rows: list[dict] = []

    for e in deduped:
        param_name = e.get("parameter", "").strip()
        alias_info = _try_alias_match(param_name)
        if alias_info is not None:
            alias_matched.append({
                "extracted": param_name,
                "canonical": alias_info["canonical"],
                "confidence": alias_info["confidence"],
                "transform": alias_info.get("transform"),
                "unit_override": alias_info.get("unit_override"),
                "_original": e,
            })
        elif _is_llm_skip(param_name):
            skipped_llm.append(e)
            _add_row(diagnostic_rows, e.get("sample_id", ""), param_name, e.get("value"), e.get("unit"),
                     None, None, None, 0.0, "skipped_known_irrelevant", "none")
        else:
            unresolved.append(e)

    logger.info(
        f"Alias map resolved {len(alias_matched)}/{len(deduped)} parameters. "
        f"Skipped {len(skipped_llm)} known-irrelevant. "
        f"{len(unresolved)} unknown name(s) reported as no_match."
    )

    # ── Step 3: Unknown names ─────────────────────────────────────────────
    # Not scored and not guessed: a name gets matched by adding it to
    # data/rules/, which keeps every match explainable.
    for e in unresolved:
        _add_row(diagnostic_rows, e.get("sample_id", ""), e.get("parameter", ""),
                 e.get("value"), e.get("unit"), None, None, None, 0.0, "no_match", "none")

    # ── Step 4: Process all matches with deterministic conversion ─────────
    all_matches = alias_matched
    extracted_lookup = {e["parameter"]: e for e in deduped}

    scored_result:      dict[str, float] = {}
    bin_values:         dict[str, float] = {}
    cum_bin_values:     dict[str, float] = {}   # total dry-weight basis
    cum_bin_values_md:  dict[str, float] = {}   # mineral-fraction basis (_md)
    _protected_grain_size: set[str] = set()     # grain-size fractions set via NEN method (Stokes/gravimetric)
    # Raw DS-basis Lutum value from a standalone pipet/gravimetric row (no
    # accompanying <2µm cumulative bin) — backfilled into cum_bin_values
    # below so Silt/Zand can still be derived via cumulative subtraction.
    _lutum_ds_backfill: float | None = None
    # Grain-size values a lab reported directly on DS basis, before any basis
    # conversion, and the extracted row behind each directly assigned canonical.
    _direct_ds_raw: dict[str, float] = {}
    _direct_source: dict[str, str] = {}

    for match in all_matches:
        extracted_name = match["extracted"]
        canonical      = match["canonical"]
        confidence     = match["confidence"]
        transform      = match.get("transform")

        original  = match.get("_original") or extracted_lookup.get(extracted_name, {})
        raw_value = original.get("value", None)
        unit      = str(original.get("unit", "")).strip()
        sample_id = original.get("sample_id", "")

        # If the alias specifies a unit_override, substitute it before conversion.
        # This lets aliases for parameter names that embed the substance (e.g.
        # "fosfaat totaal (p2o5)") correct an ambiguous raw unit string (e.g.
        # "g/kg ds") so the UNIT_CONVERSIONS table receives an unambiguous key.
        unit_override = match.get("unit_override")
        if unit_override:
            unit = unit_override

        conversion_source = "alias"

        # Gatekeeping: no match
        if canonical is None:
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, None, None, confidence, "no_match", "none")
            continue

        # Gatekeeping: low confidence
        if confidence < min_confidence:
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, None, None, confidence,
                     f"low_confidence ({confidence:.2f} < {min_confidence:.2f})", "none")
            continue

        # ── Handle raw range bins ──
        if canonical.startswith(RAW_RANGE_CANONICAL):
            if canonical not in ALL_RAW_BINS:
                logger.warning(f"Unknown raw bin '{canonical}' — skipping.")
                _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                         unit, canonical, None, None, confidence, "unknown_raw_bin", conversion_source)
                continue

            try:
                bin_val = float(
                    str(raw_value).lstrip("<>≤≥").replace(",", ".").strip()
                )
            except (TypeError, ValueError):
                _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                         unit, canonical, None, None, confidence, "value_parse_error", conversion_source)
                continue

            bin_values[canonical] = bin_val
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, bin_val, "%", confidence, "ok", conversion_source,
                     calculation_detail=f"range bin: {bin_val:.1f}%")
            continue

        # ── Handle cumulative bins (total dry-weight basis) ──
        if canonical.startswith(RAW_CUM_CANONICAL) and not canonical.endswith("_md"):
            if canonical not in ALL_RAW_CUM_BINS:
                logger.warning(f"Unknown cumulative bin '{canonical}' — skipping.")
                _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                         unit, canonical, None, None, confidence, "unknown_raw_cum_bin", conversion_source)
                continue

            try:
                cum_val = float(
                    str(raw_value).lstrip("<>≤≥").replace(",", ".").strip()
                )
            except (TypeError, ValueError):
                _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                         unit, canonical, None, None, confidence, "value_parse_error", conversion_source)
                continue

            # ── MD-basis detection: check unit string for mineral-fraction
            # indicators. Labs like Eurofins Analytico ("% min. delen") and
            # Eurofins Omegam ("% (m/m md)") report in MD basis but use
            # parameter names that match the plain alias.  Reroute to _md.
            # Labs such as Eurofins Analytico ("% min. delen") and Eurofins
            # Omegam ("% (m/m md)") report on mineral-delen basis while using a
            # parameter name that matches the plain alias. Reroute to _md so the
            # value is not converted a second time.
            if measurement_basis(extracted_name, unit) == "md":
                md_canonical = canonical + "_md"
                if md_canonical in ALL_RAW_CUM_BINS_MD:
                    _why = "unit"
                    logger.info(
                        f"[{sample_id}] Rerouting '{canonical}' -> '{md_canonical}' "
                        f"(unit '{unit}' indicates mineral-fraction basis)."
                    )
                    cum_bin_values_md[md_canonical] = cum_val
                    _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                             unit, md_canonical, cum_val, "%", confidence, "ok", conversion_source,
                             calculation_detail=f"cum(<threshold) = {cum_val:.1f}% MD [rerouted: {_why}]")
                    continue

            cum_bin_values[canonical] = cum_val
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, cum_val, "%", confidence, "ok", conversion_source,
                     calculation_detail=f"cum(<threshold) = {cum_val:.1f}% DS")
            continue

        # ── Handle cumulative bins (mineral-fraction basis, _md suffix) ──
        if canonical.startswith(RAW_CUM_CANONICAL) and canonical.endswith("_md"):
            if canonical not in ALL_RAW_CUM_BINS_MD:
                logger.warning(f"Unknown mineral-fraction cumulative bin '{canonical}' — skipping.")
                _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                         unit, canonical, None, None, confidence, "unknown_raw_cum_bin_md", conversion_source)
                continue

            try:
                cum_val = float(
                    str(raw_value).lstrip("<>≤≥").replace(",", ".").strip()
                )
            except (TypeError, ValueError):
                _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                         unit, canonical, None, None, confidence, "value_parse_error", conversion_source)
                continue

            cum_bin_values_md[canonical] = cum_val
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, cum_val, "%", confidence, "ok", conversion_source,
                     calculation_detail=f"cum(<threshold) = {cum_val:.1f}% MD")
            continue

        # ── Sidecar parameters: present in extracted, not scored, but kept for
        #    downstream calculations (e.g. Droge stof needed for bulk-density math).
        #    Stored in scored_result under their canonical name; excluded from the
        #    ordered_result / scoring_df but available in the full scored_result dict.
        if canonical in _SIDECAR_PARAMS:
            clean_sc = str(raw_value).lstrip("<>≤≥").strip().replace(",", ".")
            try:
                scored_result[canonical] = float(clean_sc)
                _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                         unit, canonical, float(clean_sc), unit, confidence,
                         "sidecar", conversion_source)
            except (TypeError, ValueError):
                _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                         unit, canonical, None, None, confidence,
                         "value_parse_error", conversion_source)
            continue

        # ── Standard canonical parameter ──
        if canonical not in REQUIRED_COLS:
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, None, None, confidence,
                     "canonical_not_in_required_cols", "none")
            continue
        if canonical in DERIVED_ONLY_CANONICALS:
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, None, None, confidence,
                     "derived_only_canonical", "none")
            continue

        # Parse raw value
        clean = str(raw_value).lstrip("<>≤≥").strip().replace(",", ".")
        try:
            numeric_value = float(clean)
        except (TypeError, ValueError):
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, None, None, confidence, "value_parse_error", "none")
            continue

        # ── Deterministic unit conversion ──
        converted_value, converted_unit, status = _convert_value(
            canonical, numeric_value, unit, transform=transform,
        )

        if status == "dropped_per_ha":
            _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                     unit, canonical, None, None, confidence, status, "none")
            continue

        # Persist first successful match per canonical column
        if status in ("ok", "identity") and canonical not in scored_result:
            scored_result[canonical] = converted_value
            _direct_source[canonical] = extracted_name
            if canonical in _GRAIN_SIZE_FRACTION_PARAMS and not _has_md_unit(unit):
                _direct_ds_raw[canonical] = converted_value
            # Track NEN-prescribed methods (Stokes/gravimetric) for grain-size fractions.
            # These must not be overwritten by laser-diffraction values from the MD series.
            if canonical in _GRAIN_SIZE_FRACTION_PARAMS:
                extracted_lower = extracted_name.lower()
                if any(kw in extracted_lower for kw in _NEN_METHOD_KEYWORDS):
                    _protected_grain_size.add(canonical)
                    logger.info(
                        f"[{sample_id}] '{canonical}': NEN-method measurement "
                        f"({extracted_name}) — protected from MD override."
                    )
                    # A standalone DS-basis Lutum row (e.g. waterbodem pipet
                    # format) has no accompanying <2µm cumulative bin, which
                    # otherwise blocks Silt/Zand derivation entirely.  Stash it
                    # so it can be backfilled into cum_bin_values as raw_cum_2um.
                    if canonical == "Lutum (fractie < 2um)" and not any(
                        ind in unit.lower() for ind in _MD_INDICATORS
                    ):
                        _lutum_ds_backfill = numeric_value

        _add_row(diagnostic_rows, sample_id, extracted_name, raw_value,
                 unit, canonical, converted_value, converted_unit,
                 confidence, status, conversion_source,
                 _conversion_note(canonical, unit, numeric_value, converted_value, converted_unit)
                 if status == "ok" else "")

    # ── User corrections (applied here, before 5c3/4 and before output) ──
    _corrections = {
        canon: float(value) for canon, value in (corrections or {}).items()
        if canon in REQUIRED_COLS and value is not None
    }
    _uncorrected: dict[str, float] = {}   # what the matcher had computed

    def _apply_corrections(grain_size: bool = True) -> None:
        for canon, value in _corrections.items():
            if not grain_size and canon in _GRAIN_SIZE_FRACTION_PARAMS:
                continue
            if canon in scored_result and scored_result[canon] != value:
                _uncorrected[canon] = scored_result[canon]   # latest recomputation
            scored_result[canon] = value

    # Grain-size corrections wait until after Step 5, which would otherwise
    # treat a corrected value as a raw lab value and re-derive or convert it.
    _apply_corrections(grain_size=False)

    # ── Step 5: Grain-size fraction derivation ────────────────────────────
    #
    # Priority order:
    #   1. Direct range bins (raw_range_*) — most granular, always preferred
    #   2. Mineral-fraction cumulative bins (_md) — correct basis for NEN classification
    #   3. Total-sample cumulative bins (plain) — fallback when no _md data present
    #
    # Once a fraction is computed by a higher-priority method it is locked and
    # lower-priority methods skip it (already_scored set).
    sample_id_repr = extracted[0].get("sample_id", "") if extracted else ""

    # A fraction the series can only approximate (RANGE_FRACTION_NOTES: <10 µm
    # from the <16 µm point, 20-63 µm from 16-63 µm) keeps the lab's own
    # measurement when the report has one: it is locked before any derivation,
    # so neither the range bins nor the cumulative series replace it.
    measured_proxy_fractions = {canon for canon in RANGE_FRACTION_NOTES if canon in scored_result}
    grain_size_computed: set[str] = set(measured_proxy_fractions)
    md_derived_fractions: set[str] = set()  # tracks which grain-size fractions came from MD series
    ds_md_factor: float | None = None   # set during Priority 3; reused by Step 5c
    ds_md_level:  str   | None = None   # human-readable factor components

    # Priority 1: direct range bins
    if bin_values:
        derived = _compute_grain_fractions(bin_values, sample_id_repr, diagnostic_rows)
        for canon, val in derived.items():
            if canon in measured_proxy_fractions:
                logger.info(
                    f"[{sample_id_repr}] '{canon}': keeping the lab's measured value "
                    f"({scored_result[canon]:.6f}) over the approximation ({val:.6f})."
                )
                continue
            if canon in scored_result:
                logger.info(
                    f"[{sample_id_repr}] '{canon}': grain-size computed value "
                    f"({val:.6f}) supersedes directly assigned value "
                    f"({scored_result[canon]:.6f})."
                )
            scored_result[canon] = val
            grain_size_computed.add(canon)

    # Priority 2: mineral-fraction cumulative bins (_md) — preferred over total-sample
    if cum_bin_values_md:
        # Infer cum_2000um_md = 100.0 when missing.  By definition, 100% of the
        # mineral fraction passes through 2mm — material > 2mm is grind/gravel
        # and is excluded from the mineral fraction before sieving.  WBO (Omegam)
        # reports typically stop at cum_1000um; without this inference, Zand and
        # (250um-2mm) fractions would fail to compute.
        if "raw_cum_2000um_md" not in cum_bin_values_md:
            cum_bin_values_md["raw_cum_2000um_md"] = 100.0
            logger.info(
                f"[{sample_id_repr}] Inferred raw_cum_2000um_md = 100.0 "
                f"(by definition: all mineral fraction passes 2mm)."
            )

        logger.info(
            f"[{sample_id_repr}] Using mineral-fraction cumulative series "
            f"({len(cum_bin_values_md)} bins) for grain-size derivation."
        )
        derived_md = _compute_grain_fractions_from_cumulative(
            cum_bin_values_md, sample_id_repr, diagnostic_rows,
            already_scored=grain_size_computed,
            bin_size_map=_CUM_BIN_SIZE_UM_MD,
            source_label="cum_grain_size_computed_md",
        )
        # already_scored was mutated in-place inside the call; update scored_result
        # for everything the function committed.
        for canon, val in derived_md.items():
            # Guard: do NOT overwrite a grain-size fraction that was set via a
            # NEN-prescribed method (Stokes sedimentation, gravimetric).  These
            # are more accurate than laser-diffraction for <2µm and take priority.
            if canon in _protected_grain_size:
                grain_size_computed.add(canon)  # lock so Priority 3 cannot recompute/overwrite
                logger.info(
                    f"[{sample_id_repr}] '{canon}': keeping NEN-method value "
                    f"({scored_result.get(canon, '?')}), skipping MD-laser "
                    f"override ({val:.2f}%)."
                )
                continue
            if canon in scored_result:
                logger.info(
                    f"[{sample_id_repr}] '{canon}': mineral-fraction cumulative value "
                    f"({val:.6f}) supersedes directly assigned value "
                    f"({scored_result[canon]:.6f})."
                )
            scored_result[canon] = val
            # Track which grain-size fractions came from MD series
            if canon in _GRAIN_SIZE_FRACTION_PARAMS:
                md_derived_fractions.add(canon)

    # Backfill raw_cum_2um from a standalone DS-basis Lutum measurement (e.g.
    # waterbodem pipet format) when the report's cumulative series has no
    # <2µm point of its own.  This lets the existing subtraction machinery
    # below derive Silt/Zand/etc. instead of leaving them unresolvable.
    if _lutum_ds_backfill is not None and "raw_cum_2um" not in cum_bin_values:
        cum_bin_values["raw_cum_2um"] = _lutum_ds_backfill
        logger.info(
            f"[{sample_id_repr}] Backfilled raw_cum_2um={_lutum_ds_backfill:.2f}% "
            f"from protected Lutum (pipet) — no <2µm cumulative bin reported; "
            f"enables Silt/Zand derivation."
        )

    # Priority 3: total-sample cumulative bins — only for fractions not yet locked
    if cum_bin_values:
        if cum_bin_values_md:
            logger.info(
                f"[{sample_id_repr}] Total-sample cumulative series present but "
                f"mineral-fraction series already used — applying only to remaining "
                f"unscored fractions."
            )
        derived_cum = _compute_grain_fractions_from_cumulative(
            cum_bin_values, sample_id_repr, diagnostic_rows,
            already_scored=grain_size_computed,
            bin_size_map=_CUM_BIN_SIZE_UM,
            source_label="cum_grain_size_computed",
        )

        # ── DS → MD conversion for Priority 3 fractions ──────────────────
        #
        # Priority 3 values are on a dry-soil (DS) basis.  The DB thresholds
        # use the NEN mineral-fraction (MD) basis.  Convert using the guru's
        # formula:
        #   factor = (100 - OSTOF - CaCO3 - KGF2000) / 100
        #   fraction_MD = fraction_DS / factor
        #
        # Fallback chain when components are missing:
        #   L1: all three → full formula
        #   L2: OSTOF + CaCO3 only → assume KGF2000=0
        #   L3: OSTOF only → assume CaCO3=0, KGF2000=0
        #   L4: try TOC×1.724 as OSTOF proxy, repeat L1-L3
        #   L5: nothing available → skip (values stay DS)
        #
        # Preferred over the component formula: the reported <2mm mineral
        # fraction of DS (raw_cum_2000um).  This is algebraically exact — the
        # derived Zand+Silt+Lutum partition sums to raw_cum_2000um by
        # construction, so dividing by raw_cum_2000um/100 guarantees the MD
        # invariant (sum ≈ 100) with no dependency on OSTOF/CaCO3/Grof.

        # The grain-size denominator is the reported < 2 mm fraction, NOT the
        # bulk mineral content from the DS/MD diagram. The two are different
        # quantities and only the former is correct here: Lutum, Silt and Zand
        # are derived by subtraction from this same cumulative series, so they
        # sum to raw_cum_2000um by construction. Dividing by raw_cum_2000um/100
        # is what makes them sum to 100 on the mineral basis. Substituting the
        # bulk mineral fraction (100 - OS - kalk - grof) breaks that invariant:
        # measured across lab reports it pushes Lutum+Silt+Zand to 107-123
        # and drives eleven fractions above 100%.
        cum2mm = cum_bin_values.get("raw_cum_2000um")
        if cum2mm is not None and 0.0 < cum2mm <= 100.0:
            ds_md_factor = cum2mm / 100.0
            ds_md_level = f"grond<2mm={cum2mm:.2f}"
            logger.info(
                f"[{sample_id_repr}] MF from reported <2mm fraction: "
                f"{cum2mm:.2f}/100 = {ds_md_factor:.4f}."
            )
        else:
            # No < 2 mm endpoint reported, so the partition invariant cannot be
            # used. Fall back to the bulk mineral fraction, which is the best
            # remaining estimate of the mineral denominator.
            _mf_pct, _mf_prov = mineral_fraction_pct(scored_result, cum_bin_values, sample_id_repr)
            if _mf_pct is not None:
                ds_md_factor = _mf_pct / 100.0
                ds_md_level = _mf_prov
                logger.info(
                    f"[{sample_id_repr}] No <2mm endpoint; using bulk mineral "
                    f"fraction {_mf_pct:.2f}% [{_mf_prov}] -> factor {ds_md_factor:.4f}."
                )
                if ds_md_factor < 0.5:
                    logger.warning(
                        f"[{sample_id_repr}] Mineral fraction only {_mf_pct:.2f}% of DS "
                        f"[{_mf_prov}]; converted fractions will be large."
                    )
            else:
                logger.warning(
                    f"[{sample_id_repr}] DS->MD conversion skipped: {_mf_prov}. "
                    f"Dry-solids fractions remain on DS basis."
                )

        # ── Rescale directly-measured (protected) grain-size values ──────
        #
        # A directly-measured NEN-method value (Stokes/gravimetric/pipet) —
        # e.g. a lab report that gives pipet Lutum but no separate <2µm
        # cumulative sieve point — never appears in derived_cum, so it must
        # be rescaled here rather than inside the per-canon loop below.
        # Protection is a *method* guard (don't substitute a cumulative-
        # subtraction-derived value for it); ÷MF still re-expresses the SAME
        # preserved measurement against the mineral denominator.
        for canon in _protected_grain_size:
            direct_val = scored_result.get(canon)
            if direct_val is None:
                continue
            # NEN method protection is about which value wins, not which basis
            # it is on. These values carry a dry-solids unit, so they are still
            # rescaled onto the mineral denominator; the protection only stops a
            # laser-derived value overwriting the measurement itself.
            if ds_md_factor is not None and ds_md_factor < 1.0:
                final_val = round(convert_grain_size_basis(
                    direct_val, ds_md_factor * 100.0, to="md"), 6)
                scored_result[canon] = final_val
                logger.info(
                    f"[{sample_id_repr}] '{canon}': NEN-method value preserved, "
                    f"basis rescaled DS->MD: {direct_val:.4f}% / {ds_md_factor:.4f} "
                    f"= {final_val:.4f}% [{ds_md_level}]."
                )
                _add_row(
                    diagnostic_rows,
                    sample_id=sample_id_repr,
                    extracted_parameter=f"[DS->MD] {canon}",
                    extracted_value=str(direct_val),
                    extracted_unit="% DS",
                    canonical_parameter=canon,
                    converted_value=final_val,
                    converted_unit="% MD",
                    confidence=1.0,
                    status="ok" if final_val <= 100.0 else "basis_conversion_implausible",
                    conversion_source="ds_to_md",
                    calculation_detail=(
                        f"{direct_val:.1f}% DS / {ds_md_factor:.3f} = {final_val:.1f}% MD "
                        f"({ds_md_level}) [NEN measurement preserved; basis rescaled]"
                    ),
                )
            else:
                logger.info(
                    f"[{sample_id_repr}] '{canon}': keeping NEN-method value "
                    f"({direct_val}) unconverted - mineral fraction unavailable."
                )
                _add_row(
                    diagnostic_rows,
                    sample_id=sample_id_repr,
                    extracted_parameter=f"[DS->MD skipped] {canon}",
                    extracted_value=str(direct_val),
                    extracted_unit="% DS",
                    canonical_parameter=canon,
                    converted_value=direct_val,
                    converted_unit="% DS_unconverted",
                    confidence=0.5,
                    status="basis_unconverted",
                    conversion_source="ds_to_md_skipped",
                    calculation_detail=f"mineral fraction unavailable ({ds_md_level}) - left on DS basis",
                )

        for canon, val in derived_cum.items():
            # A directly-measured NEN-method value already takes priority
            # (rescaled above, if applicable) — don't let the cumulative-
            # subtraction-derived value overwrite it here.
            if canon in _protected_grain_size:
                logger.info(
                    f"[{sample_id_repr}] '{canon}': skipping DS-cumulative "
                    f"override ({val:.2f}%) — NEN-method value takes priority."
                )
                continue

            final_val = val
            # Priority 3 values are on dry-soil (DS) basis.  The DB thresholds
            # use NEN mineral-fraction (MD) basis.  Convert grain-size fractions
            # via:  fraction_MD = fraction_DS / mineral_factor.  This applies
            # uniformly to all grain-size fractions, including Lutum — basis
            # conversion re-expresses the same measurement against the mineral
            # denominator, it does not substitute a different measurement.
            if ds_md_factor is not None and ds_md_factor < 1.0:
                final_val = round(val / ds_md_factor, 6)
                logger.info(
                    f"[{sample_id_repr}] '{canon}': DS→MD conversion "
                    f"{val:.4f}% / {ds_md_factor:.4f} = {final_val:.4f}% "
                    f"[{ds_md_level}]"
                )
                _add_row(
                    diagnostic_rows,
                    sample_id=sample_id_repr,
                    extracted_parameter=f"[DS→MD] {canon}",
                    extracted_value=str(val),
                    extracted_unit="% DS",
                    canonical_parameter=canon,
                    converted_value=final_val,
                    converted_unit="% MD",
                    confidence=1.0,
                    status="ok",
                    conversion_source="ds_to_md",
                    calculation_detail=f"{val:.1f}% DS / {ds_md_factor:.3f} = {final_val:.1f}% MD ({ds_md_level})",
                )
            elif ds_md_factor is None and canon in _GRAIN_SIZE_FRACTION_PARAMS:
                # MF unavailable — flag rather than silently mis-scoring.
                _add_row(
                    diagnostic_rows,
                    sample_id=sample_id_repr,
                    extracted_parameter=f"[DS→MD skipped] {canon}",
                    extracted_value=str(val),
                    extracted_unit="% DS",
                    canonical_parameter=canon,
                    converted_value=val,
                    converted_unit="% DS_unconverted",
                    confidence=0.5,
                    status="basis_unconverted",
                    conversion_source="ds_to_md_skipped",
                    calculation_detail="MF unavailable (no <2mm bin, no OSTOF/TOC) — value left on DS basis",
                )

            if canon in scored_result:
                logger.info(
                    f"[{sample_id_repr}] '{canon}': cumulative grain-size computed value "
                    f"({final_val:.6f}) supersedes directly assigned value "
                    f"({scored_result[canon]:.6f})."
                )
            scored_result[canon] = final_val

    # ── Step 5b: Populate 'Minerale Delen < 16um' from _md cumulative data ─
    #
    # raw_cum_16um_md is "% of mineral fraction < 16um" on MD basis.
    # Kept on MD basis — DB thresholds expect mineral-fraction basis (NEN).
    _md16_canon = "Minerale Delen < 16um"
    if "raw_cum_16um_md" in cum_bin_values_md:
        md16_val = cum_bin_values_md["raw_cum_16um_md"]
        # The MD-basis cumulative <16µm is the authoritative value for this
        # "% MD" field. It supersedes any value already assigned from a
        # whole-soil source — notably the BemestingsWijzer "Slib (<16 µm)",
        # which is a percentage of the whole sample, not of the mineral
        # fraction. A whole-soil slib figure is only a fallback for reports
        # that carry no MD-basis <16µm data at all (then this block never
        # fires and the alias value stands).
        _prev16 = scored_result.get(_md16_canon)
        if _prev16 is not None and abs(_prev16 - md16_val) > 1e-9:
            logger.info(
                f"[{sample_id_repr}] '{_md16_canon}': MD-basis cum(<16µm) "
                f"({md16_val:.1f}% MD) supersedes prior whole-soil value "
                f"({_prev16:.1f}%)."
            )
        scored_result[_md16_canon] = md16_val
        md_derived_fractions.add(_md16_canon)  # diagnostic tracking
        logger.info(
            f"[{sample_id_repr}] '{_md16_canon}' populated from "
            f"raw_cum_16um_md = {md16_val:.1f}% MD (kept on MD basis)."
        )
        _add_row(
            diagnostic_rows,
            sample_id=sample_id_repr,
            extracted_parameter=f"[derived] {_md16_canon}",
            extracted_value=str(md16_val),
            extracted_unit="% MD",
            canonical_parameter=_md16_canon,
            converted_value=md16_val,
            converted_unit="%",
            confidence=1.0,
            status="ok",
            conversion_source="cum_md_direct",
            calculation_detail=f"from cum(<16µm) MD = {md16_val:.1f}%",
        )

    # ── Step 5b': Populate 'Minerale Delen < 16um' from DS-native series ───
    #
    # DS-only reports (e.g. waterbodem pipet format) have no _md series, so
    # Step 5b above never fires.  raw_cum_16um is on DS basis and must be
    # ÷MF-converted like any other Priority 3 fraction — reuse ds_md_factor
    # computed above (same variable Step 5c reuses).
    if (
        _md16_canon not in scored_result
        and "raw_cum_16um" in cum_bin_values
        and ds_md_factor is not None
        and ds_md_factor < 1.0
    ):
        md16_ds_val = cum_bin_values["raw_cum_16um"]
        md16_val = round(md16_ds_val / ds_md_factor, 6)
        scored_result[_md16_canon] = md16_val
        md_derived_fractions.add(_md16_canon)  # diagnostic tracking
        logger.info(
            f"[{sample_id_repr}] '{_md16_canon}' populated from DS→MD: "
            f"{md16_ds_val:.2f}% / {ds_md_factor:.4f} = {md16_val:.2f}% MD "
            f"[{ds_md_level}]."
        )
        _add_row(
            diagnostic_rows,
            sample_id=sample_id_repr,
            extracted_parameter=f"[DS→MD] {_md16_canon}",
            extracted_value=str(md16_ds_val),
            extracted_unit="% DS",
            canonical_parameter=_md16_canon,
            converted_value=md16_val,
            converted_unit="% MD",
            confidence=1.0,
            status="ok",
            conversion_source="ds_to_md",
            calculation_detail=f"{md16_ds_val:.1f}% DS / {ds_md_factor:.3f} = {md16_val:.1f}% MD ({ds_md_level})",
        )

    # ── Step 5c: Directly-aliased Lutum ─────────────────────────────────────
    #
    # A directly-aliased Lutum value (e.g. NEN-method pipet/Stokes) is left as
    # assigned here — no code runs in this step.  If it came from cumulative
    # DS data instead, it is ÷MF-converted in the Priority 3 loop above like
    # any other grain-size fraction.  If cumulative MD data provided it, it is
    # already on MD basis and stays there — the CBC scoring thresholds expect
    # MD basis throughout.

    # ── Step 5c½: Derive Gloeiverlies from Gloeirest ─────────────────────
    #
    # Gloeiverlies (loss on ignition, EigID=42) = 100 − Gloeirest.
    # Used by ceramic/brick targets (Keramische, Handgevormde, Exctrusie ≤ 8%).
    #
    # Only derive when Gloeiverlies is not directly reported by the lab.
    # Gloeirest is a sidecar (not scored) that only Gloeirest rows fill.
    _gv_canon = "Gloeiverlies"
    if _gv_canon not in scored_result:
        _pre_md = scored_result.get("Gloeirest")
        if _pre_md is not None and _pre_md > 0:
            _gv_val = round(100.0 - _pre_md, 6)
            scored_result[_gv_canon] = _gv_val
            logger.info(
                f"[{sample_id_repr}] '{_gv_canon}' derived from Gloeirest: "
                f"100 - {_pre_md:.2f} = {_gv_val:.2f}%"
            )
            _add_row(
                diagnostic_rows,
                sample_id=sample_id_repr,
                extracted_parameter=f"[derived] {_gv_canon}",
                extracted_value=f"100 - {_pre_md:.2f}",
                extracted_unit="%",
                canonical_parameter=_gv_canon,
                converted_value=_gv_val,
                converted_unit="%",
                confidence=0.90,
                status="ok",
                conversion_source="derived_from_gloeirest",
                calculation_detail=f"Gloeiverlies = 100 - Gloeirest({_pre_md:.2f}%) = {_gv_val:.2f}%",
            )

    _apply_corrections()   # grain-size derivation above may have replaced one

    # ── Step 5c¾: CBC DS-basis grain size and MD cumulative fractions ────
    #
    # CBC norms put zand, silt, lutum and the sand sub-fractions on dry-
    # solids basis and the "minerale delen < x" fractions on mineral basis.
    # These are separate canonicals, so the MD values above are left as they
    # are. Each DS value takes the first of:
    #   1. the value the lab reported directly on DS basis (e.g. gravimetric
    #      lutum in % ds), before any basis conversion;
    #   2. the DS-basis cumulative series (raw_cum_* without _md);
    #   3. the MD value x a DS factor: the lab's own mineral share when it
    #      reports a DS series (its "< 2 mm" in % DS), otherwise L =
    #      ds_basis_factor (CBC: 1 - gloeiverlies - kalk - grof).
    # Using the lab's factor in 3 keeps every DS value of a sample on the
    # same basis as the ones from 1 and 2.
    # Exception: in CBC DS/MD diagram dry solids include gravel > 2 mm,
    # and some labs' DS series leave it out (Omegam/AQUON: "< 2 mm" equals
    # 100 - gloeiverlies - kalk although gravel is reported). Then the series
    # is re-expressed on L, cum x L / (lab's "< 2 mm" / 100), which keeps the
    # lab's curve, and 3 uses L too . See DECISIONS.md.
    _ds_factor, _ds_factor_note = ds_basis_factor(scored_result, ds_organic_order(ds_organic_term))
    _ds_factor_src = "md_x_L"
    _lab_lt2mm = cum_bin_values.get("raw_cum_2000um")
    _grof = scored_result.get("Grof materiaal (fractie)")
    _cum_scale = 1.0
    if _lab_lt2mm and _ds_factor is not None and _grof:
        _without_gravel = _ds_factor * 100.0 + _grof   # 100 - organic - kalk
        if abs(_lab_lt2mm - _without_gravel) <= DS_SERIES_GRAVEL_TOLERANCE:
            _cum_scale = _ds_factor * 100.0 / _lab_lt2mm
    if _lab_lt2mm and _cum_scale == 1.0:
        _ds_factor = _lab_lt2mm / 100.0
        _ds_factor_note = f"lab: grond<2mm = {_lab_lt2mm:.2f}% DS"
        _ds_factor_src = "md_x_lab"
    elif not _lab_lt2mm:
        # Some labs (AL-West sedigraph) print a few fractions on both bases
        # without a "< 2 mm" share. Their ratio is the lab's own MD -> DS factor
        # for this sample, used instead of L only when such a pair exists
        # . The pair with the largest DS value is the one
        # least affected by the lab's rounding.
        _pairs = [
            (cum_bin_values[_bin], cum_bin_values_md[f"{_bin}_md"], _bin)
            for _bin in cum_bin_values
            if f"{_bin}_md" in cum_bin_values_md
            and cum_bin_values[_bin] > 0 and cum_bin_values_md[f"{_bin}_md"] > 0
        ]
        if _pairs:
            _pair_ds, _pair_md, _pair_bin = max(_pairs)
            if 0.0 < _pair_ds / _pair_md <= 1.0:
                _ds_factor = _pair_ds / _pair_md
                _ds_factor_note = (f"lab: {_pair_bin} = {_pair_ds:.2f}% DS / {_pair_md:.2f}% MD")
                _ds_factor_src = "md_x_lab_pair"
    _ds_done: dict[str, tuple[float, str, str]] = {}   # canon -> (value, source, detail)
    for _ds_canon, (_md_canon, (_upper, _lower)) in _DS_BASIS_FRACTIONS.items():
        if _md_canon in _direct_ds_raw:
            _val = _direct_ds_raw[_md_canon]
            _src, _detail = "lab_ds", f"reported on DS basis ({_direct_source.get(_md_canon, '')})"
        elif _upper in cum_bin_values and (_lower is None or _lower in cum_bin_values):
            _cum = cum_bin_values[_upper] - (cum_bin_values[_lower] if _lower else 0.0)
            _val = _cum * _cum_scale
            _src = "cum_ds"
            _detail = f"cum({_upper}) - cum({_lower})" if _lower else f"cum({_upper})"
            if abs(_cum_scale - 1.0) > 1e-9:
                _detail += (f" = {_cum:.2f}% x {_cum_scale:.4f} (lab < 2 mm = {_lab_lt2mm:.2f}% DS"
                            f" -> {_ds_factor_note})")
        elif scored_result.get(_md_canon) is not None and _ds_factor is not None:
            _val = scored_result[_md_canon] * _ds_factor
            _src = _ds_factor_src
            _detail = f"{scored_result[_md_canon]:.2f}% MD x {_ds_factor:.4f} ({_ds_factor_note})"
        else:
            continue
        if _val >= 0:
            _ds_done[_ds_canon] = (round(_val, 6), _src, _detail)

    # A corrected DS fraction feeds the sums below; its own row comes from the
    # correction, not from here.
    for _ds_canon in list(_ds_done):
        if _ds_canon in _corrections:
            _uncorrected[_ds_canon] = _ds_done[_ds_canon][0]
            _ds_done[_ds_canon] = (_corrections[_ds_canon], "user_correction", "")

    if "Lutumgehalte (% ds)" in _ds_done and "Siltgehalte (% ds)" in _ds_done:
        _ds_done["Leemfractie lutum+silt (% ds)"] = (
            round(_ds_done["Lutumgehalte (% ds)"][0] + _ds_done["Siltgehalte (% ds)"][0], 6),
            "sum", "Lutumgehalte (% ds) + Siltgehalte (% ds)")
    if "Lutumgehalte (% ds)" in _ds_done and scored_result.get("Gehalte organische stof") is not None:
        _ds_done["Organische stof + lutum (% ds)"] = (
            round(scored_result["Gehalte organische stof"] + _ds_done["Lutumgehalte (% ds)"][0], 6),
            "sum", "Gehalte organische stof + Lutumgehalte (% ds)")

    for _ds_canon, (_val, _src, _detail) in _ds_done.items():
        scored_result[_ds_canon] = _val
        if _src == "user_correction":
            continue
        _add_row(
            diagnostic_rows,
            sample_id=sample_id_repr,
            extracted_parameter=f"[DS basis] {_ds_canon}",
            extracted_value=str(_val),
            extracted_unit="% DS",
            canonical_parameter=_ds_canon,
            converted_value=_val,
            converted_unit="% DS",
            confidence=1.0,
            status="ok",
            conversion_source=_src,
            calculation_detail=_detail,
        )

    for _md_canon, _bin in _MD_CUMULATIVE_FRACTIONS.items():
        _md_bin = f"{_bin}_md"
        if _md_bin in cum_bin_values_md:
            _val = cum_bin_values_md[_md_bin]
            _src, _detail = "cum_md_direct", f"cum({_md_bin}) = {_val:.1f}% MD"
        elif _bin in cum_bin_values and ds_md_factor is not None and ds_md_factor < 1.0:
            # DS-only report: same DS -> MD factor as Step 5b' (raw_cum_2000um)
            _val = cum_bin_values[_bin] / ds_md_factor
            _src = "ds_to_md"
            _detail = f"{cum_bin_values[_bin]:.1f}% DS / {ds_md_factor:.3f} ({ds_md_level})"
        else:
            continue
        scored_result[_md_canon] = round(_val, 6)
        _add_row(
            diagnostic_rows,
            sample_id=sample_id_repr,
            extracted_parameter=f"[derived] {_md_canon}",
            extracted_value=str(round(_val, 6)),
            extracted_unit="% MD",
            canonical_parameter=_md_canon,
            converted_value=round(_val, 6),
            converted_unit="% MD",
            confidence=1.0,
            status="ok",
            conversion_source=_src,
            calculation_detail=_detail,
        )

    # ── Step 5e: Derived parameters ──────────────────────────────────────
    #
    # Compute parameters that can be derived from already-converted canonicals
    # when not directly reported by the lab.  Uses DERIVED_PARAMS from
    # matcher_config.py.  Never overwrites a directly matched value.
    #
    # Handles alternate derivations (e.g. "C/N verhouding (via OM)") by
    # stripping the "(via ...)" suffix to find the target canonical, then
    # trying derivations in priority order.

    # Group derivations by target canonical
    _deriv_targets: dict[str, list] = {}
    for _dk, _ds in DERIVED_PARAMS.items():
        _target = re.sub(r"\s*\(via\s+.*\)\s*$", "", _dk).strip()
        _deriv_targets.setdefault(_target, []).append((_dk, _ds))

    # Sort each group by priority (lower = preferred)
    for _t in _deriv_targets:
        _deriv_targets[_t].sort(key=lambda x: x[1].get("priority", 99))

    for _target_canon, _derivations in _deriv_targets.items():
        if _target_canon in scored_result:
            continue  # Already directly matched — never overwrite
        if _target_canon not in REQUIRED_COLS:
            continue  # Not a scoring parameter

        for _dk, _spec in _derivations:
            _inputs = _spec["inputs"]
            _input_vals: dict[str, float] = {}
            _all_present = True
            for _inp in _inputs:
                _v = scored_result.get(_inp)
                if _v is None or _v < 0:
                    _all_present = False
                    break
                _input_vals[_inp] = _v

            if not _all_present:
                continue

            try:
                _derived_val = _spec["expression"](_input_vals)
            except (ZeroDivisionError, TypeError, ValueError):
                continue

            if _derived_val is None:
                continue

            _derived_val = round(_derived_val, 6)
            scored_result[_target_canon] = _derived_val
            _conf = _spec.get("confidence", 0.80)
            logger.info(
                f"[{sample_id_repr}] Step 5e: '{_target_canon}' derived via "
                f"'{_dk}': {_derived_val:.4f} (confidence {_conf})"
            )
            _add_row(
                diagnostic_rows,
                sample_id=sample_id_repr,
                extracted_parameter=f"[derived] {_target_canon}",
                extracted_value=f"from {', '.join(_inputs)}",
                extracted_unit="-",
                canonical_parameter=_target_canon,
                converted_value=_derived_val,
                converted_unit="-",
                confidence=_conf,
                status="ok",
                conversion_source=f"derived:{_dk}",
                calculation_detail=_spec.get("notes", ""),
            )
            break  # First successful derivation wins (by priority)

    _apply_corrections()
    for canon, value in _corrections.items():
        original = _uncorrected.get(canon)
        _add_row(
            diagnostic_rows,
            sample_id=sample_id_repr,
            extracted_parameter=f"[corrected] {canon}",
            extracted_value="" if original is None else str(original),
            extracted_unit=TARGET_UNITS.get(canon, ""),
            canonical_parameter=canon,
            converted_value=value,
            converted_unit=TARGET_UNITS.get(canon, ""),
            confidence=1.0,
            status="ok",
            conversion_source="user_correction",
            calculation_detail=(f"corrected by user; computed value was {original:g}"
                                if original is not None else "added by user; the report had no value"),
        )

    # ── Return ────────────────────────────────────────────────────────────
    n_ok = sum(1 for r in diagnostic_rows if r["status"] in ("ok", "identity"))
    logger.info(f"Matched {n_ok}/{len(extracted)} extracted parameters successfully.")

    ordered_result = {col: scored_result.get(col, -1) for col in REQUIRED_COLS}
    scoring_df = pd.DataFrame([ordered_result])
    scoring_df.index = ["Value"]
    scoring_df.columns.name = "Parameter"

    if diagnostic:
        diagnostic_df = pd.DataFrame(diagnostic_rows)
        return diagnostic_df, scoring_df

    return scoring_df


# ── Internal helper ───────────────────────────────────────────────────────

def _add_row(
    rows: list, sample_id, extracted_parameter, extracted_value,
    extracted_unit, canonical_parameter, converted_value, converted_unit,
    confidence, status, conversion_source,
    calculation_detail: str = "",
) -> None:
    rows.append({
        "sample_id":           sample_id,
        "extracted_parameter": extracted_parameter,
        "extracted_value":     extracted_value,
        "extracted_unit":      extracted_unit,
        "canonical_parameter": canonical_parameter,
        "converted_value":     (
            round(converted_value, 2)
            if isinstance(converted_value, float)
            else converted_value
        ),
        "converted_unit":      converted_unit,
        "confidence":          confidence,
        "status":              status,
        "conversion_source":   conversion_source,
        "calculation_detail":  calculation_detail,
    })
