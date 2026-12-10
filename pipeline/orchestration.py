"""
orchestration.py
----------------
The glue between pipeline stages that decides what gets scored.

These used to live inline in the backend next to the SQL that persists their
results (services/pipeline.py, merger_service.py, database.py,
routes/analysis.py). They are here so the backend and the testing site
(testing_site/) run the same code: the testing site cannot import the backend
(it needs a live Postgres), and a copy would drift. Anything that changes a
value between extraction and a CBC score belongs in pipeline/, not beside a
query.

Everything here is pure: no DB, no network.
"""
from __future__ import annotations

import os
from typing import Iterable, Iterator

import pandas as pd

from pipeline.FeatureList import REQUIRED_COLS


# ── Matching ────────────────────────────────────────────────────────────────

def match_min_confidence() -> float:
    """Minimum matcher confidence, from CBC_MATCH_MIN_CONFIDENCE (default 0.7).

    The upload path and the merge path both use this. The merge path was once
    hardcoded to 0.7 while upload read the environment, so a merged sample was
    scored more strictly than the samples it was merged from.
    """
    try:
        value = float(os.environ.get("CBC_MATCH_MIN_CONFIDENCE", "0.7"))
    except ValueError:
        value = 0.7
    return max(0.0, min(1.0, value))


def iter_sample_inputs(extracted_df: pd.DataFrame) -> Iterator[tuple[str, list[dict]]]:
    """Yield (sample_id, match_parameters input) per sample, in sorted order."""
    sample_ids = sorted(str(value) for value in extracted_df["sample_id"].dropna().unique())
    for sample_id in sample_ids:
        sample_rows = extracted_df[extracted_df["sample_id"] == sample_id]
        yield sample_id, [
            {
                "parameter": row["parameter"],
                "value": row["value"],
                "unit": row.get("unit", ""),
                "sample_id": sample_id,
            }
            for _, row in sample_rows.iterrows()
        ]


# ── Persistence shapes ──────────────────────────────────────────────────────
# What survives a write to and read back from Postgres. The merge path scores
# rows reloaded from extracted_parameters, not the parser's DataFrame, so these
# conversions are part of what gets scored.

def stored_extraction_rows(rows: Iterable[dict]) -> list[dict]:
    """extracted_parameters rows as written: text values, NaN -> None.

    Columns other than sample_id, parameter, value, unit and source_format
    (qualifier, LLM confidence columns) are not stored.
    """
    return [
        {
            "sample_id": str(row.get("sample_id", "")),
            "parameter": str(row.get("parameter", "")),
            "value": None if pd.isna(row.get("value")) else str(row.get("value")),
            "unit": None if pd.isna(row.get("unit")) else str(row.get("unit")),
            "source_format": (
                None if pd.isna(row.get("source_format", None))
                else str(row.get("source_format", "") or "")
            ),
        }
        for row in rows
    ]


def reloaded_param_rows(rows: Iterable[dict]) -> list[dict]:
    """Stored rows as the merge approval step reloads them."""
    return [
        {"parameter": r["parameter"] or "", "value": r["value"], "unit": r["unit"] or ""}
        for r in rows
    ]


def stored_score_values(scoring_df: pd.DataFrame) -> dict[str, float | None]:
    """scored_parameters values as written: -1 and NaN become NULL."""
    if scoring_df.empty:
        return {}
    row = scoring_df.iloc[0]
    values: dict[str, float | None] = {}
    for parameter, value in row.items():
        if parameter in {"SampleID", "DateProcessed"}:
            continue
        if value is None or pd.isna(value) or value == -1:
            values[str(parameter)] = None
        else:
            values[str(parameter)] = float(value)
    return values


def combine_stored_scores(rows_oldest_first: Iterable[dict]) -> dict[str, float | None]:
    """A sample's scores across documents: per parameter, the most recent
    non-NULL write wins.

    Rows are {parameter, value} ordered by updated_at ascending. Every
    document writes every REQUIRED_COLS parameter, NULL where it has no value,
    so a later document that lacks a value must not erase an earlier
    document's real one. A parameter is NULL only when no
    document has a value for it.
    """
    scores: dict[str, float | None] = {}
    for row in rows_oldest_first:
        if row["value"] is not None or row["parameter"] not in scores:
            scores[row["parameter"]] = row["value"]
    return scores


def samples_covered_by_merges(
    sources: dict[str, set[str]],
    approved_merges: Iterable[dict],
) -> set[str]:
    """Document-level samples the analysis page leaves out because approved
    merges replace them (show only the merged sample).

    `sources` maps a sample id to the documents it comes from; each merge is
    its merge_metadata (wbo_/supplement_ document_id and sample_id). A sample
    is covered when every one of its source documents is a side of an approved
    merge that uses it, so one that also comes from an unmerged document stays
    listed. The samples remain in the database and under their documents.
    """
    merged_sides: set[tuple[str, str]] = set()
    for meta in approved_merges:
        for side in ("wbo", "supplement"):
            document_id, sample_id = meta.get(f"{side}_document_id"), meta.get(f"{side}_sample_id")
            if document_id and sample_id:
                merged_sides.add((document_id, sample_id))
                # An identical copy of the side in another document (set aside
                # by the pairing) is covered by the same merge.
                for duplicate in meta.get(f"{side}_duplicate_document_ids") or []:
                    merged_sides.add((duplicate, sample_id))
    return {
        sample_id for sample_id, documents in sources.items()
        if documents and all((document_id, sample_id) in merged_sides for document_id in documents)
    }


# ── Scoring ─────────────────────────────────────────────────────────────────

def build_cbc_input(scores: dict[str, float | None], sample_id: str) -> pd.DataFrame:
    """One-row wide frame over REQUIRED_COLS, as run_cbc expects."""
    row = {column: scores.get(column) for column in REQUIRED_COLS}
    row["SampleID"] = sample_id
    row["DateProcessed"] = ""
    return pd.DataFrame([row])
