"""Values that cannot be right as reported: flagged, never changed.

Monitoring only. The lab measures and we analyse, so a value that breaks a
physical rule keeps its number and its score; the app shows a warning next to
it and in the report so a person can check the lab report. Two kinds of rule:

- range: a percentage outside 0-100, a pH outside 0-14, a negative amount.
  E.g. a Gloeirest of 110 % gives a Gloeiverlies of -10 %.
- order: a finer cumulative fraction above a coarser one, or a sub-fraction
  above its total. E.g. "< 16 um" 61.7 % with "< 63 um" 22.8 %.
- sum: Lutum + Silt + Zand above 105 %. Usually not an error in either lab
  method: the lab measured clay twice (gravimetric or pipet, and laser), the
  two disagree, and we take the gravimetric lutum next to the laser silt and
  sand per CBC methodology. The warning names the laser clay value so the
  reader sees the method difference.

Shared by the backend (/api/analysis) and the testing site.
"""

from __future__ import annotations

import math

from pipeline.FeatureList import REQUIRED_COLS

PERCENT_PARAMETERS: tuple[str, ...] = (
    "Zand (63um < fractie < 2mm)", "(250um < fractie < 2mm)", "(63um < fractie < 250um)",
    "Silt (2um < fractie < 63um)", "(20 < fractie < 63um)", "Leemfractie (fractie < 10um)",
    "Lutum (fractie < 2um)", "Leem (lutum+silt)",
    "Zandgehalte (% ds)", "Siltgehalte (% ds)", "Lutumgehalte (% ds)", "Leemfractie lutum+silt (% ds)",
    "Fractie 63-250um (% ds)", "Fractie 250um-2mm (% ds)", "Organische stof + lutum (% ds)",
    "Minerale Delen < 2um", "Minerale Delen < 16um", "Minerale Delen < 63um", "Minerale Delen < 250um",
    "Gehalte organische koolstof (TOC)", "Gehalte organische stof", "Kalk (CaCO3)",
    "Grof materiaal (fractie)", "Gloeiverlies", "Zwavel totaal", "Wateroplosbare Zouten (chloride)",
    "CEC bezetting totaal", "CEC bezetting calcium", "CEC bezetting kalium", "CEC bezetting magnesium",
)

# (smaller, larger): the first can never exceed the second.
ORDER_RULES: tuple[tuple[str, str], ...] = (
    ("Minerale Delen < 2um", "Minerale Delen < 16um"),
    ("Minerale Delen < 16um", "Minerale Delen < 63um"),
    ("Minerale Delen < 63um", "Minerale Delen < 250um"),
    ("(63um < fractie < 250um)", "Zand (63um < fractie < 2mm)"),
    ("(250um < fractie < 2mm)", "Zand (63um < fractie < 2mm)"),
    ("(20 < fractie < 63um)", "Silt (2um < fractie < 63um)"),
    ("Fractie 63-250um (% ds)", "Zandgehalte (% ds)"),
    ("Fractie 250um-2mm (% ds)", "Zandgehalte (% ds)"),
)

# Lab values carry one decimal; an MD value divided by a DS factor can drift a
# little further, so order rules get a slightly wider margin.
RANGE_TOLERANCE = 0.1
ORDER_TOLERANCE = 0.2

GRAIN_SIZE_PARTS: tuple[str, str, str] = (
    "Lutum (fractie < 2um)", "Silt (2um < fractie < 63um)", "Zand (63um < fractie < 2mm)",
)
# Lutum + Silt + Zand above this is reported as a method difference.
SUM_LIMIT = 105.0
# The clay fraction from the lab's own grain-size curve (laser), compared
# with the lutum that is used.
CURVE_CLAY = "Minerale Delen < 2um"

_MISSING_VALUE = -1.0   # run_cbc's "no value" sentinel


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or number == _MISSING_VALUE:
        return None
    return number


def _limits(parameter: str) -> tuple[float, float | None]:
    if parameter in PERCENT_PARAMETERS:
        return 0.0, 100.0
    if parameter == "pH-waarde":
        return 0.0, 14.0
    return 0.0, None


def check_plausibility(values: dict) -> list[dict]:
    """Warnings for one sample's canonical values ({parameter: value}), in
    REQUIRED_COLS order. Each warning is
    {"parameter", "value", "rule": "below_min" | "above_max" | "exceeds" |
     "sum_exceeds", "limit", "related", "related_value"}; "related" names the
    parameter an order rule compares against (None for range rules). For
    sum_exceeds, "value" is Lutum + Silt + Zand and "related" is the clay
    fraction of the lab's grain-size curve when it differs from the lutum."""
    warnings: list[dict] = []
    for parameter in REQUIRED_COLS:
        value = _number(values.get(parameter))
        if value is None:
            continue
        low, high = _limits(parameter)
        if value < low - RANGE_TOLERANCE:
            warnings.append({"parameter": parameter, "value": value, "rule": "below_min",
                             "limit": low, "related": None, "related_value": None})
        elif high is not None and value > high + RANGE_TOLERANCE:
            warnings.append({"parameter": parameter, "value": value, "rule": "above_max",
                             "limit": high, "related": None, "related_value": None})
    for smaller, larger in ORDER_RULES:
        small, large = _number(values.get(smaller)), _number(values.get(larger))
        if small is not None and large is not None and small > large + ORDER_TOLERANCE:
            warnings.append({"parameter": smaller, "value": small, "rule": "exceeds",
                             "limit": large, "related": larger, "related_value": large})
    parts = [_number(values.get(name)) for name in GRAIN_SIZE_PARTS]
    if all(part is not None for part in parts) and sum(parts) > SUM_LIMIT:
        lutum, curve_clay = parts[0], _number(values.get(CURVE_CLAY))
        differs = curve_clay is not None and abs(curve_clay - lutum) > ORDER_TOLERANCE
        warnings.append({"parameter": GRAIN_SIZE_PARTS[0], "value": round(sum(parts), 1),
                         "rule": "sum_exceeds", "limit": 100.0,
                         "related": CURVE_CLAY if differs else None,
                         "related_value": curve_clay if differs else None})
    return warnings
