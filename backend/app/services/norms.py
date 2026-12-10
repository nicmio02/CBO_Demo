"""Criteria norms: the weighted rules as stored, and user changes to their limits.

The rules database (data/CBO_rules.db, built from data/rules/*.csv) is never
changed here; a change to a criterion's limits is applied in memory with
pipeline.cbc_rules.apply_norm_overrides.
"""
from __future__ import annotations

import logging
import math
import sqlite3

from fastapi import HTTPException

from pipeline.cbc_rules import NO_MAX, NO_MIN
from pipeline.matcher import TARGET_UNITS

logger = logging.getLogger(__name__)


def load_criteria_rules(db_path: str) -> list[dict]:
    """The weighted HEEFT rows (the ones run_cbc scores) with their target and
    parameter names. The display columns (Basis, NormText, Source, ...) exist
    only in CBO_rules.db, so they are read through h.* when present.

    Monitoring only: on failure it logs and returns no rules (no breakdown)."""
    try:
        db = sqlite3.connect(db_path, timeout=5)
        try:
            cursor = db.execute(
                "SELECT h.*, t.Name AS TargetName, COALESCE(e.Name, CAST(h.EigID AS TEXT)) AS EigName "
                "FROM HEEFT h JOIN TARGET t ON t.TargetID = h.TargetID "
                "LEFT JOIN EIGENSCHAP e ON e.EigID = h.EigID "
                "WHERE h.Weight != 0 ORDER BY h.HeeftID"
            )
            cols = [d[0] for d in cursor.description]
            return [dict(zip(cols, row)) for row in cursor]
        finally:
            db.close()
    except Exception:
        logger.exception("Could not read the rules for the criteria breakdown")
        return []


def validate_norm_overrides(requested, rules: list[dict]) -> dict:
    """The request's what-if limits as {(target, parameter): (min, max)}, after
    checking each names a scored criterion and is a usable limit (422 if not)."""
    known = {(h["TargetName"], h["EigName"]) for h in rules}
    overrides: dict = {}
    for item in requested or []:
        key = (item.target, item.parameter)
        label = f"{item.target} / {item.parameter}"
        if key not in known:
            raise HTTPException(status_code=422, detail=f"Onbekend criterium: {label}.")
        if key in overrides:
            raise HTTPException(status_code=422, detail=f"Criterium staat er twee keer in: {label}.")
        limits = (item.min, item.max)
        if all(limit is None for limit in limits):
            raise HTTPException(status_code=422, detail=f"Geef minstens een grens op voor {label}.")
        if any(limit is not None and (not math.isfinite(limit) or limit < 0) for limit in limits):
            raise HTTPException(status_code=422, detail=f"Een grens moet een getal van 0 of meer zijn ({label}).")
        if item.min is not None and item.max is not None and item.min > item.max:
            raise HTTPException(status_code=422, detail=f"Het minimum is groter dan het maximum ({label}).")
        overrides[key] = limits
    return overrides


def _limit(value, sentinel: float, below: bool) -> float | None:
    """A stored limit as a number, None for HEEFT's "no limit" values."""
    if value is None:
        return None
    number = float(value)
    return None if (number <= sentinel if below else number >= sentinel) else number


def default_limits(rule: dict) -> tuple[float | None, float | None]:
    return _limit(rule.get("Min"), NO_MIN, True), _limit(rule.get("Max"), NO_MAX, False)


def _rules_by_key(rules: list[dict]) -> dict:
    return {(h["TargetName"], h["EigName"]): h for h in rules}


def saved_norm_overrides(rows: list[dict], rules: list[dict]) -> dict:
    """The saved changes that still name a scored criterion, in the shape
    run_cbc takes; a change whose criterion no longer exists is left out."""
    known = _rules_by_key(rules)
    return {
        (row["target"], row["parameter"]): (row["min_value"], row["max_value"])
        for row in rows
        if (row["target"], row["parameter"]) in known
    }


def describe_saved_norms(rows: list[dict], rules: list[dict]) -> list[dict]:
    """Each saved change with the current default, and whether that default
    changed since it was saved or the criterion no longer exists."""
    known = _rules_by_key(rules)
    described = []
    for row in rows:
        rule = known.get((row["target"], row["parameter"]))
        current_min, current_max = default_limits(rule) if rule else (None, None)
        described.append({
            "target": row["target"],
            "parameter": row["parameter"],
            "unit": (rule.get("Unit") if rule else None) or TARGET_UNITS.get(row["parameter"]),
            "min": row["min_value"],
            "max": row["max_value"],
            "default_min": current_min,
            "default_max": current_max,
            "saved_default_min": row["default_min"],
            "saved_default_max": row["default_max"],
            "default_changed": bool(rule) and (current_min, current_max) != (row["default_min"], row["default_max"]),
            "stale": rule is None,
            "updated_at": row["updated_at"],
        })
    return described


def rows_to_save(overrides: dict, rules: list[dict]) -> list[dict]:
    """Validated changes as rows, each with the default it replaces."""
    known = _rules_by_key(rules)
    rows = []
    for (target, parameter), (low, high) in overrides.items():
        default_min, default_max = default_limits(known[(target, parameter)])
        rows.append({
            "target": target, "parameter": parameter, "min": low, "max": high,
            "default_min": default_min, "default_max": default_max,
        })
    return rows
