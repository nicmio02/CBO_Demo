"""Grade a run against ground truth, stage by stage."""
from __future__ import annotations

import re

_NUMBER_RE = re.compile(r"^([<>]=?|≤|≥)?\s*(-?\d+(?:\.\d+)?(?:e-?\d+)?)$", re.IGNORECASE)


def normalise_value(value):
    """'12,30' and '12.3' are the same value; '<0,5' keeps its qualifier."""
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    if text == "":
        return None
    candidate = text.replace(",", ".")
    match = _NUMBER_RE.match(candidate)
    if match:
        return (match.group(1) or "", float(match.group(2)))
    return text.casefold()


def values_equal(a, b) -> bool:
    na, nb = normalise_value(a), normalise_value(b)
    if isinstance(na, tuple) and isinstance(nb, tuple):
        return na[0] == nb[0] and abs(na[1] - nb[1]) <= 1e-9 * max(1.0, abs(na[1]))
    return na == nb


def normalise_unit(unit) -> str:
    return re.sub(r"\s+", "", str(unit or "")).replace("µ", "u").replace("μ", "u").casefold()


def _ratio(num: int, den: int):
    return None if den == 0 else round(num / den, 4)


def grade_extraction(stored_rows: list[dict], truth: dict) -> dict:
    extraction = truth.get("extraction") or {}
    actual = {(r["sample_id"], r["parameter"]): r for r in stored_rows
              if not r["parameter"].startswith("__")}
    rows = []

    def add(status, sample_id, parameter, actual_row=None, expected=None):
        rows.append({
            "status": status, "sample_id": sample_id, "parameter": parameter,
            "actual_value": actual_row and actual_row["value"],
            "actual_unit": actual_row and actual_row["unit"],
            "expected_value": expected and expected.get("value"),
            "expected_unit": expected and expected.get("unit"),
        })

    def compare(key, actual_row, expected):
        if not values_equal(actual_row["value"], expected.get("value")):
            add("wrong_value", *key, actual_row, expected)
        elif normalise_unit(actual_row["unit"]) != normalise_unit(expected.get("unit")):
            add("wrong_unit", *key, actual_row, expected)
        else:
            add("correct", *key, actual_row, expected)

    for key, row in actual.items():
        entry = extraction.get(key[0], {}).get(key[1])
        if entry is None:
            add("unreviewed", *key, row)
        elif entry["status"] == "absent":
            add("extra", *key, row, entry)
        else:
            compare(key, row, entry)

    for sample_id, params in extraction.items():
        for parameter, entry in params.items():
            if (sample_id, parameter) not in actual and entry["status"] != "absent":
                add("missed", sample_id, parameter, None, entry)

    for entry in truth.get("missing") or []:
        key = (entry["sample_id"], entry["parameter"])
        if key in actual:
            if extraction.get(key[0], {}).get(key[1]) is None:
                # Found now, reviewed as missing before: grade it, replacing "unreviewed"
                rows[:] = [r for r in rows if not (r["status"] == "unreviewed"
                                                   and (r["sample_id"], r["parameter"]) == key)]
                compare(key, actual[key], entry)
        else:
            add("missed", *key, None, entry)

    counts = {s: 0 for s in ("correct", "wrong_value", "wrong_unit", "extra", "missed", "unreviewed")}
    for r in rows:
        counts[r["status"]] += 1
    wrong = counts["wrong_value"] + counts["wrong_unit"]
    return {
        "counts": counts,
        "precision": _ratio(counts["correct"], counts["correct"] + wrong + counts["extra"]),
        "recall": _ratio(counts["correct"], counts["correct"] + wrong + counts["missed"]),
        "reviewed_fraction": _ratio(len(actual) - counts["unreviewed"], len(actual)),
        "rows": sorted(rows, key=lambda r: (r["status"] == "correct", r["status"] == "unreviewed",
                                            r["sample_id"], r["parameter"])),
    }


# Diagnostic statuses where the matcher named a canonical but did not score it.
_NOT_SCORED = ("no_match", "skipped_known_irrelevant", "llm_unavailable", "value_parse_error",
               "low_confidence", "unknown_raw_")


def scored_canonical(diagnostic_row: dict):
    """The canonical a raw parameter actually landed on, or None."""
    status = str(diagnostic_row.get("status") or "")
    if any(status.startswith(s) for s in _NOT_SCORED):
        return None
    return diagnostic_row.get("canonical_parameter") or None


def grade_matching(doc: dict, truth: dict) -> dict:
    expected = truth.get("matching") or {}
    rows = []
    for label, canonical in expected.items():
        seen = set()
        for sample in doc.get("samples", []):
            for d in sample.get("diagnostic", []):
                if d.get("extracted_parameter") == label:
                    seen.add(scored_canonical(d))
        if not seen:
            status = "not_extracted"
        elif seen == {canonical}:
            status = "correct"
        elif canonical is not None and seen == {None}:
            status = "unmatched"
        else:
            status = "wrong"
        rows.append({"parameter": label, "expected": canonical,
                     "actual": sorted(seen, key=lambda v: (v is None, v or "")), "status": status})
    counts = {s: sum(1 for r in rows if r["status"] == s)
              for s in ("correct", "wrong", "unmatched", "not_extracted")}
    return {"counts": counts, "accuracy": _ratio(counts["correct"], len(rows) - counts["not_extracted"]),
            "rows": rows}


def downstream_impact(actual_samples: list[dict], truth_samples: list[dict]) -> dict:
    """Actual per-document results vs the same stages run on the ground truth."""
    truth_by_id = {s["sample_id"]: s for s in truth_samples}
    actual_by_id = {s["sample_id"]: s for s in actual_samples}
    samples = []
    for sample_id in sorted(set(truth_by_id) | set(actual_by_id)):
        a, t = actual_by_id.get(sample_id), truth_by_id.get(sample_id)
        a_vals = a["values"] if a else {}
        t_vals = t["values"] if t else {}
        values = [
            {"parameter": p, "actual": a_vals.get(p), "truth": t_vals.get(p)}
            for p in sorted(set(a_vals) | set(t_vals))
            if not _same_number(a_vals.get(p), t_vals.get(p))
        ]
        a_scores = a["document_only_score"]["scores"] if a else {}
        t_scores = t["document_only_score"]["scores"] if t else {}
        scores = [
            {"target": k, "actual": a_scores.get(k), "truth": t_scores.get(k)}
            for k in sorted(set(a_scores) | set(t_scores))
            if not _same_number(a_scores.get(k), t_scores.get(k))
        ]
        samples.append({"sample_id": sample_id, "in_actual": a is not None, "in_truth": t is not None,
                        "value_changes": values, "score_changes": scores})
    return {
        "samples": samples,
        "values_affected": sum(len(s["value_changes"]) for s in samples),
        "scores_affected": sum(len(s["score_changes"]) for s in samples),
        "max_score_change": max(
            (abs((c["actual"] or 0) - (c["truth"] or 0)) for s in samples for c in s["score_changes"]),
            default=0,
        ),
    }


def _same_number(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)))
