"""What changed since an earlier run: per PDF, and per session."""
from __future__ import annotations

from testing_site.server.grading import _same_number


def _num(a, b) -> bool:
    try:
        return _same_number(a, b)
    except (TypeError, ValueError):
        return a == b


def _keyed_changes(before: dict, after: dict, equal=_num) -> dict:
    added = [{"key": k, "after": after[k]} for k in sorted(set(after) - set(before))]
    removed = [{"key": k, "before": before[k]} for k in sorted(set(before) - set(after))]
    changed = [{"key": k, "before": before[k], "after": after[k]}
               for k in sorted(set(before) & set(after)) if not equal(before[k], after[k])]
    return {"added": added, "removed": removed, "changed": changed,
            "total": len(added) + len(removed) + len(changed)}


def _extraction(doc: dict) -> dict:
    return {f"{r['sample_id']} · {r['parameter']}": f"{r['value']} {r['unit'] or ''}".strip()
            for r in doc.get("stored_rows", []) if not r["parameter"].startswith("__")}


def _canonical(samples: list[dict], field: str = "values") -> dict:
    return {f"{s['sample_id']} · {p}": v for s in samples for p, v in (s.get(field) or {}).items()
            if v is not None}


def _scores(samples: list[dict], nested: str | None = "document_only_score") -> dict:
    out = {}
    for s in samples:
        scores = (s.get(nested) or {}).get("scores", {}) if nested else s.get("scores", {})
        for target, value in scores.items():
            out[f"{s['sample_id']} · {target}"] = value
    return out


def diff_document(before: dict, after: dict) -> dict:
    """One PDF in two runs: format, pages, extraction, matched values, scores."""
    facts = {}
    for label, get in (
        ("format", lambda d: (d.get("trace") or {}).get("format")),
        ("selected pages", lambda d: d.get("selected_pages")),
        ("text engine", lambda d: (d.get("trace") or {}).get("text_engine")),
        ("error", lambda d: d.get("error")),
    ):
        if get(before) != get(after):
            facts[label] = {"before": get(before), "after": get(after)}
    return {
        "facts": facts,
        "extraction": _keyed_changes(_extraction(before), _extraction(after), equal=lambda a, b: a == b),
        "canonical_values": _keyed_changes(_canonical(before.get("samples", [])),
                                           _canonical(after.get("samples", []))),
        "document_scores": _keyed_changes(_scores(before.get("samples", [])),
                                          _scores(after.get("samples", []))),
    }


def _pairings(result: dict) -> dict:
    return {p["sample_id"]: f"Case {p['case']}: {p['wbo']['sample_id']} + {p['supplement']['sample_id']}"
            for p in result.get("merge", {}).get("pairings", [])}


def diff_session(before: dict, after: dict) -> dict:
    """The session's merge and final scored samples in two runs."""
    return {
        "pairings": _keyed_changes(_pairings(before), _pairings(after), equal=lambda a, b: a == b),
        "final_values": _keyed_changes(_canonical(before.get("samples", []), "input"),
                                       _canonical(after.get("samples", []), "input")),
        "final_scores": _keyed_changes(_scores(before.get("samples", []), None),
                                       _scores(after.get("samples", []), None)),
    }
