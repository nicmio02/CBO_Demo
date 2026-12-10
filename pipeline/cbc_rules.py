# src/cbc_rules.py
"""
CBC rule engine (advanced) — evaluates samples against target criteria.

Returns normalised scores, scoring matrix, distance matrices, and spec types.
"""

import sqlite3
import pandas as pd

# HEEFT's "no limit" values: Min 0 is no lower limit, Max 999999 no upper limit.
NO_MIN = 0.0
NO_MAX = 999999.0


def apply_norm_overrides(rows: list[dict], overrides: dict | None, name_of) -> list[dict]:
    """Criteria rows with what-if limits for the overridden (target, parameter) pairs.

    `overrides` maps (target name, parameter) -> (min, max), None meaning no
    limit; `name_of(row)` gives a row's (target name, parameter). The rules
    database is never changed: an override lives only in the request that
    carries it. Overridden rows keep their limits as DefaultMin/DefaultMax.
    """
    if not overrides:
        return rows
    result = []
    for row in rows:
        limits = overrides.get(name_of(row))
        if limits is None:
            result.append(row)
            continue
        low, high = limits
        result.append({
            **row,
            "Min": NO_MIN if low is None else float(low),
            "Max": NO_MAX if high is None else float(high),
            "DefaultMin": row.get("Min"),
            "DefaultMax": row.get("Max"),
            "NormOverridden": True,
        })
    return result


def run_cbc(input_df: pd.DataFrame, dbFile: str, norm_overrides: dict | None = None):
    """
    Evaluate a sample against target criteria stored in an SQLite database.

    Parameters
    ----------
    input_df : pd.DataFrame
        DataFrame containing one or more samples with columns matching EIGENSCHAP.
        Only the first row is evaluated. Must contain 'SampleID' and 'DateProcessed'.
    dbFile : str
        Path to SQLite database containing TARGET, EIGENSCHAP, and HEEFT tables.
    norm_overrides : dict, optional
        What-if limits, see apply_norm_overrides. None scores the rules as stored.

    Returns
    -------
    results : dict
        Normalised scores per target (0-1).
    scoring_matrix : pd.DataFrame
        EigName x TargetName with values {-1, 0, 1}.
    distance_matrix : pd.DataFrame
        Percentage distances from spec limits.
    absolute_distance_matrix : pd.DataFrame
        Absolute distances from spec limits.
    spec_type_matrix : pd.DataFrame
        Spec type per cell ('range', 'min_only', 'max_only', 'none').
    coverage : dict
        Per target: {"present_weight", "total_weight", "fraction"} describing how
        much of the target's weighted criteria the sample actually has values
        for. A score is normalised only over the criteria present, so a sample
        measuring one criterion out of sixteen can score 1.0; `fraction` is what
        tells a reader how much that score is worth. Show it with the score.
    """

    def get_tables(*table_names):
        db = sqlite3.connect(dbFile, timeout=5)
        try:
            tables = {}
            for name in table_names:
                cs = db.execute(f"SELECT * FROM {name}")
                cols = [d[0] for d in cs.description]
                tables[name] = [dict(zip(cols, row)) for row in cs]
        finally:
            db.close()
        return tables

    tables     = get_tables("TARGET", "EIGENSCHAP", "HEEFT")
    target     = tables["TARGET"]
    eigenschap = tables["EIGENSCHAP"]
    heeft      = tables["HEEFT"]

    # Build sample dict: EigID -> float value (or -1 sentinel for missing)
    row = input_df.iloc[0]
    sample = {}
    for e in eigenschap:
        name = str(e["Name"])
        if name in input_df.columns and pd.notna(row[name]):
            try:
                sample[str(e["EigID"])] = float(row[name])
            except (ValueError, TypeError):
                sample[str(e["EigID"])] = -1
        else:
            sample[str(e["EigID"])] = -1

    eig_name_map = {str(e["EigID"]): e["Name"] for e in eigenschap}
    target_name_map = {str(t["TargetID"]): t["Name"] for t in target}
    heeft = apply_norm_overrides(
        heeft,
        norm_overrides,
        lambda h: (target_name_map.get(str(h["TargetID"])), eig_name_map.get(str(h["EigID"]))),
    )

    target_scores = {str(t["TargetID"]): 0 for t in target}
    target_max    = {str(t["TargetID"]): 0 for t in target}
    # Every weighted criterion the target defines, whether or not this sample
    # has a value for it. target_max counts only the ones present, which is what
    # normalises the score; this counts all of them, so callers can report how
    # much of the target the score actually rests on.
    target_total  = {str(t["TargetID"]): 0 for t in target}
    target_n_present = {str(t["TargetID"]): 0 for t in target}
    target_n_total   = {str(t["TargetID"]): 0 for t in target}
    pass_fail_matrix = []

    UPPER_SENTINEL = NO_MAX
    LOWER_SENTINEL = NO_MIN

    for h in heeft:
        if h["Weight"] == 0:
            continue

        eig_id   = str(h["EigID"])
        s        = sample.get(eig_id, -1)
        eig_name = eig_name_map.get(eig_id, eig_id)

        has_min = h["Min"] is not None and h["Min"] > LOWER_SENTINEL
        has_max = h["Max"] is not None and h["Max"] < UPPER_SENTINEL

        # A criterion without limits can neither pass nor fail, so it counts
        # towards neither the score nor the coverage. build_rules_db.py
        # refuses such rows; this guards a hand-edited database.
        if not (has_min or has_max):
            pass_fail_matrix.append({
                "TargetID":        h["TargetID"],
                "EigID":           h["EigID"],
                "EigName":         eig_name,
                "SampleValue":     s,
                "Passed":          -1,
                "Distance":        None,
                "AbsoluteDistance": None,
                "SpecType":        "none",
            })
            continue

        target_total[str(h["TargetID"])] += h["Weight"]
        target_n_total[str(h["TargetID"])] += 1

        if s == -1:
            pass_fail_matrix.append({
                "TargetID":        h["TargetID"],
                "EigID":           h["EigID"],
                "EigName":         eig_name,
                "SampleValue":     s,
                "Passed":          -1,
                "Distance":        None,
                "AbsoluteDistance": None,
                "SpecType":        None,
            })
            continue

        target_max[str(h["TargetID"])] += h["Weight"]
        target_n_present[str(h["TargetID"])] += 1

        if has_min and has_max:
            spec_type = "range"
        elif has_min:
            spec_type = "min_only"
        else:
            spec_type = "max_only"

        passed            = 0
        distance          = None
        absolute_distance = None

        if has_min and has_max:
            distance_low  = s - h["Min"]
            distance_high = h["Max"] - s

            passed = 1 if h["Min"] <= s <= h["Max"] else 0

            absolute_distance = (distance_low, distance_high)

            spec_range = h["Max"] - h["Min"]
            if distance_low < 0:
                distance_low_pct = (distance_low / abs(h["Min"])) * 100 if h["Min"] != 0 else distance_low
            else:
                distance_low_pct = (distance_low / spec_range) * 100 if spec_range > 0 else 0

            if distance_high < 0:
                distance_high_pct = (distance_high / abs(h["Max"])) * 100 if h["Max"] != 0 else distance_high
            else:
                distance_high_pct = (distance_high / spec_range) * 100 if spec_range > 0 else 0

            distance = (distance_low_pct, distance_high_pct)

        elif has_min:
            distance_low      = s - h["Min"]
            passed            = 1 if s >= h["Min"] else 0
            absolute_distance = distance_low
            distance          = (distance_low / abs(h["Min"])) * 100 if h["Min"] != 0 else distance_low

        elif has_max:
            distance_high     = h["Max"] - s
            passed            = 1 if s <= h["Max"] else 0
            absolute_distance = distance_high
            distance          = (distance_high / abs(h["Max"])) * 100 if h["Max"] != 0 else distance_high

        if passed == 1:
            target_scores[str(h["TargetID"])] += h["Weight"]

        pass_fail_matrix.append({
            "TargetID":         h["TargetID"],
            "EigID":            h["EigID"],
            "EigName":          eig_name,
            "SampleValue":      s,
            "Passed":           passed,
            "Distance":         distance,
            "AbsoluteDistance":  absolute_distance,
            "SpecType":         spec_type,
        })

    # Normalised scores.
    #
    # A criterion the sample has no value for is left out of the denominator
    # rather than counted as a failure: absent means unknown, not unsuitable.
    # That makes a sample with one measured criterion out of sixteen score the
    # same as one that satisfies all sixteen, so `coverage` reports how much of
    # each target the score rests on and callers are expected to show it.
    results = {}
    coverage = {}
    for t in target:
        tid = str(t["TargetID"])
        results[t["Name"]] = (
            target_scores[tid] / target_max[tid] if target_max[tid] > 0 else 0
        )
        total = target_total[tid]
        coverage[t["Name"]] = {
            "fraction": (target_max[tid] / total) if total > 0 else 0.0,
            "present_weight": float(target_max[tid]),
            "total_weight": float(total),
            "criteria_present": target_n_present[tid],
            "criteria_total": target_n_total[tid],
        }

    pass_fail_df = pd.DataFrame(pass_fail_matrix)
    if pass_fail_df.empty:
        return results, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), coverage

    target_map = {t["TargetID"]: t["Name"] for t in target}
    pass_fail_df["TargetName"] = pass_fail_df["TargetID"].map(target_map)

    def pivot(values_col, fill=None, dtype=None):
        p = pass_fail_df.pivot_table(
            index="EigName",
            columns="TargetName",
            values=values_col,
            aggfunc="first",
        )
        if fill is not None:
            p = p.fillna(fill)
        if dtype is not None:
            p = p.astype(dtype)
        return p

    scoring_matrix           = pivot("Passed",          fill=-1, dtype=int)
    distance_matrix          = pivot("Distance")
    absolute_distance_matrix = pivot("AbsoluteDistance")
    spec_type_matrix         = pivot("SpecType")

    # Align all matrices to the scoring matrix index/columns: pivot_table drops
    # rows and columns that are all NaN, e.g. a target whose criteria all lack a
    # value has no Distance column.
    distance_matrix, absolute_distance_matrix, spec_type_matrix = (
        mat.reindex(index=scoring_matrix.index, columns=scoring_matrix.columns)
        for mat in (distance_matrix, absolute_distance_matrix, spec_type_matrix)
    )

    return results, scoring_matrix, distance_matrix, absolute_distance_matrix, spec_type_matrix, coverage


def evaluate_flags(input_df: pd.DataFrame, dbFile: str) -> dict:
    """
    Evaluate the per-sample indicator flags stored in the rules database's
    FLAG table (e.g. "Zandafscheiding haalbaar": Zandgehalte >= 50 % ds).

    Flags are shown next to the target scores and are not part of any of them.
    A rules database without a FLAG table has no flags.

    Returns
    -------
    dict
        Flag name -> {"parameter", "value", "unit", "min", "max", "passed"},
        where passed is True, False, or None when the sample has no value.
        "min"/"max" are None when the flag has no such limit.
    """
    db = sqlite3.connect(dbFile, timeout=5)
    try:
        has_flags = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='FLAG'"
        ).fetchone()
        rows = db.execute("SELECT Name, EigName, Min, Max, Unit FROM FLAG ORDER BY FlagID").fetchall() \
            if has_flags else []
    finally:
        db.close()

    row = input_df.iloc[0]
    flags = {}
    for name, eig_name, lo, hi, unit in rows:
        value = None
        if eig_name in input_df.columns and pd.notna(row[eig_name]):
            try:
                value = float(row[eig_name])
            except (ValueError, TypeError):
                value = None
        lo = lo if lo > 0 else None          # same sentinels as HEEFT
        hi = hi if hi < 999999 else None
        passed = None
        if value is not None:
            passed = (lo is None or value >= lo) and (hi is None or value <= hi)
        flags[name] = {"parameter": eig_name, "value": value, "unit": unit,
                       "min": lo, "max": hi, "passed": passed}
    return flags
