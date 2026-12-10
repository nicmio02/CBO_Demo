"""Hand-checked expected values for a PDF, one file per PDF keyed by its SHA-256.

    testing_site/ground_truth/<sha256>.json   (gitignored: client data)

{
  "pdf_sha256": "...", "filename": "...", "reviewed_by": "...", "updated": "...",
  "extraction": {"<sample_id>": {"<raw parameter>": {"value": "...", "unit": "...",
                                                      "status": "correct|corrected|absent"}}},
  "missing":   [{"sample_id": "...", "parameter": "...", "value": "...", "unit": "..."}],
  "matching":  {"<raw parameter>": "<canonical parameter or null for 'should not score'>"}
}

"status" records what the reviewer did; "value"/"unit" are always the expected
values. "absent" means the row should not have been extracted at all.
"""
from __future__ import annotations

import json

from testing_site.server import paths
from testing_site.server.sessions import now, pdf_path

STATUSES = {"correct", "corrected", "absent"}


def _path(sha: str):
    pdf_path(sha)  # validates the hash
    return paths.GROUND_TRUTH_DIR / f"{sha}.json"


def load(sha: str) -> dict | None:
    path = _path(sha)
    if not path.exists():
        return None
    return json.loads(path.read_text())


def empty(sha: str, filename: str) -> dict:
    return {"pdf_sha256": sha, "filename": filename, "reviewed_by": "", "updated": None,
            "extraction": {}, "missing": [], "matching": {}}


def save(sha: str, data: dict) -> dict:
    extraction: dict[str, dict[str, dict]] = {}
    for sample_id, params in (data.get("extraction") or {}).items():
        for parameter, entry in (params or {}).items():
            status = entry.get("status")
            if status not in STATUSES:
                raise ValueError(f"{sample_id} / {parameter}: status must be one of {sorted(STATUSES)}")
            extraction.setdefault(str(sample_id), {})[str(parameter)] = {
                "value": None if entry.get("value") is None else str(entry.get("value")),
                "unit": None if entry.get("unit") is None else str(entry.get("unit")),
                "status": status,
            }
    missing = []
    for entry in data.get("missing") or []:
        if not entry.get("sample_id") or not entry.get("parameter"):
            raise ValueError("A missing value needs a sample id and a parameter")
        missing.append({k: None if entry.get(k) is None else str(entry.get(k))
                        for k in ("sample_id", "parameter", "value", "unit")})
    matching = {str(k): (None if v in (None, "") else str(v))
                for k, v in (data.get("matching") or {}).items()}
    clean = {
        "pdf_sha256": sha,
        "filename": str(data.get("filename") or ""),
        "reviewed_by": str(data.get("reviewed_by") or ""),
        "updated": now(),
        "extraction": extraction,
        "missing": missing,
        "matching": matching,
    }
    _path(sha).write_text(json.dumps(clean, ensure_ascii=False, indent=1))
    return clean


def truth_rows(truth: dict, stored_rows: list[dict]) -> list[dict]:
    """The extraction as it should have been: actual rows with the reviewer's
    corrections applied, "absent" rows dropped and missed values added.
    Rows nobody reviewed are kept as extracted."""
    extraction = truth.get("extraction") or {}
    rows, seen = [], set()
    for row in stored_rows:
        if row["parameter"].startswith("__"):
            continue
        key = (row["sample_id"], row["parameter"])
        seen.add(key)
        entry = extraction.get(row["sample_id"], {}).get(row["parameter"])
        if entry is None:
            rows.append({k: row[k] for k in ("sample_id", "parameter", "value", "unit")})
        elif entry["status"] != "absent":
            rows.append({"sample_id": row["sample_id"], "parameter": row["parameter"],
                         "value": entry["value"], "unit": entry["unit"] or ""})
    for sample_id, params in extraction.items():
        for parameter, entry in params.items():
            if (sample_id, parameter) not in seen and entry["status"] != "absent":
                rows.append({"sample_id": sample_id, "parameter": parameter,
                             "value": entry["value"], "unit": entry["unit"] or ""})
                seen.add((sample_id, parameter))
    for entry in truth.get("missing") or []:
        key = (entry["sample_id"], entry["parameter"])
        if key not in seen:
            rows.append({"sample_id": entry["sample_id"], "parameter": entry["parameter"],
                         "value": entry["value"], "unit": entry["unit"] or ""})
            seen.add(key)
    return rows
