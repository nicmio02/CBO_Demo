"""Whether a sample has a complete grain-size distribution.

Monitoring only: the analysis is least reliable without grain size, and a
sample missing it is usually missing much more, so the app warns about it in
the sample picker and the report. Nothing scores from this.

Complete means lutum, silt and sand are all present, on either basis (MD or
DS-basis canonicals). Lutum alone is not enough: WBO-only samples often
report just lutum, and those are exactly the weak ones.
"""

from __future__ import annotations

import math

GRAIN_SIZE_PARTS: dict[str, tuple[str, ...]] = {
    "lutum": ("Lutum (fractie < 2um)", "Lutumgehalte (% ds)"),
    "silt": ("Silt (2um < fractie < 63um)", "Siltgehalte (% ds)"),
    "zand": ("Zand (63um < fractie < 2mm)", "Zandgehalte (% ds)"),
}

GRAIN_SIZE_PARAMETERS: tuple[str, ...] = tuple(
    name for names in GRAIN_SIZE_PARTS.values() for name in names
)

_MISSING_VALUE = -1.0   # run_cbc's "no value" sentinel


def _has_value(value) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return not math.isnan(number) and number != _MISSING_VALUE


def grain_size_status(scores: dict) -> dict:
    """{"complete": bool, "found": [...]} for one sample's scores
    ({parameter: value}); "found" lists the parts present, in the order
    lutum, silt, zand."""
    found = [
        part for part, names in GRAIN_SIZE_PARTS.items()
        if any(_has_value(scores.get(name)) for name in names)
    ]
    return {"complete": len(found) == len(GRAIN_SIZE_PARTS), "found": found}
