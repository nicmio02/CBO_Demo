"""Run a session's PDFs through every backend stage and record what each did.

Only pipeline.* is called, in the order and with the arguments the backend
uses (services/pipeline.py process_document_job, merger_service
propose/approve, routes/analysis.py run_analysis). The database round trips
are replayed with the shared shape helpers in pipeline/orchestration.py, so a
value here is the value the live site would store and score.

Where the backend's order or arguments matter, the comment names the backend
line it mirrors.
"""
from __future__ import annotations

import contextlib
import io
import logging
import os
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from typing import Callable

import pandas as pd

from testing_site.server import paths
from testing_site.server.serialize import jsonable, records

from pipeline import ai_crosscheck, matcher
from pipeline.cbc_rules import evaluate_flags, run_cbc
from pipeline.matcher import TARGET_UNITS
from pipeline.orchestration import (
    build_cbc_input,
    combine_stored_scores,
    iter_sample_inputs,
    match_min_confidence,
    reloaded_param_rows,
    samples_covered_by_merges,
    stored_extraction_rows,
    stored_score_values,
)
from pipeline.page_selection import default_selected_pages, extract_page_metadata
from pipeline.plausibility import check_plausibility
from pipeline.sample_merger import (
    group_into_document_samples,
    merged_sample_id,
    pairing_display_name,
    propose_pairings,
    rebuild_merged_rows,
    rows_for_role,
)
from pipeline.smart_parser_two_pass import process_generic_report

Progress = Callable[[str], None]

# Runs change process-wide state (the Gemini key in os.environ, the Gemini
# reader's cached client, stdout capture), so only one runs at a time.
RUN_LOCK = threading.Lock()

_LLM_ENV_VARS = ("GEMINI_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")


def _reset_llm_clients() -> None:
    llm_module = sys.modules.get("pipeline.parsers.parser_llm_fallback")
    if llm_module is not None:
        llm_module.client = None


@contextmanager
def llm_mode(enabled: bool):
    """Expose the Gemini key only when the run asks for the AI check."""
    saved = {name: os.environ.get(name) for name in _LLM_ENV_VARS}
    key = paths.gemini_key() if enabled else None
    for name in _LLM_ENV_VARS:
        os.environ.pop(name, None)
    if key:
        # The backend does os.environ.setdefault("GEMINI_KEY", settings.gemini_key)
        os.environ["GEMINI_KEY"] = key
    _reset_llm_clients()
    try:
        yield key
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        _reset_llm_clients()


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(f"{record.levelname}: {record.getMessage()}")
        except Exception:
            pass


@contextmanager
def captured():
    """Collect what the pipeline prints and logs; parsers explain themselves there."""
    handler = _Capture()
    root = logging.getLogger()
    root.addHandler(handler)
    out = io.StringIO()
    result: dict = {}
    try:
        with contextlib.redirect_stdout(out):
            yield result
    finally:
        root.removeHandler(handler)
        result["stdout"] = [line for line in out.getvalue().splitlines() if line.strip()]
        result["log"] = handler.lines


def _match(rows: list[dict], *, min_confidence: float) -> dict:
    """match_parameters with diagnostic=True, as the backend calls it."""
    kwargs = {"min_confidence": min_confidence, "diagnostic": True}
    started = time.perf_counter()
    error = None
    diagnostic_df = scoring_df = None
    with captured() as cap:
        try:
            result = matcher.match_parameters(rows, **kwargs)
            diagnostic_df, scoring_df = result if isinstance(result, tuple) else (None, result)
        except Exception as exc:  # the backend treats this as a failed sample
            error = f"{type(exc).__name__}: {exc}"
    duration_ms = int((time.perf_counter() - started) * 1000)

    conversion_sources: list[str] = []
    if diagnostic_df is not None and not diagnostic_df.empty and "conversion_source" in diagnostic_df:
        conversion_sources = sorted(
            str(v) for v in diagnostic_df["conversion_source"].dropna().unique() if str(v)
        )
    # Same route label the backend records (services/pipeline.py sample_route)
    route = "matcher_alias_plus_gemini" if "ai" in conversion_sources else "matcher_alias_only"
    if diagnostic_df is None:
        route = "matcher_unknown"

    scoring_empty = scoring_df is None or scoring_df.empty
    values = {} if scoring_empty else stored_score_values(scoring_df)
    return {
        "input_rows": jsonable(rows),
        "diagnostic": records(diagnostic_df),
        "values": values,
        "scoring_empty": scoring_empty,
        "matched_count": sum(1 for v in values.values() if v is not None),
        "route": route,
        "conversion_sources": conversion_sources,
        "duration_ms": duration_ms,
        "log": cap["log"] + cap["stdout"],
        "error": error,
    }


# ── Scoring ─────────────────────────────────────────────────────────────────

def load_rules() -> dict:
    """The rule tables run_cbc reads, for display."""
    db = sqlite3.connect(str(paths.rules_db_path()), timeout=5)
    try:
        def table(name: str) -> list[dict]:
            cursor = db.execute(f"SELECT * FROM {name}")
            cols = [d[0] for d in cursor.description]
            return [dict(zip(cols, row)) for row in cursor]
        return {"TARGET": table("TARGET"), "EIGENSCHAP": table("EIGENSCHAP"), "HEEFT": table("HEEFT")}
    finally:
        db.close()


def score_sample(scores: dict[str, float | None], sample_id: str, rules: dict) -> dict:
    """run_cbc on one sample, as routes/analysis.py run_analysis does, plus the
    per-criterion breakdown behind each target score."""
    wide = build_cbc_input(scores, sample_id)
    results, scoring_m, dist_m, abs_m, spec_m, coverage = run_cbc(wide, str(paths.rules_db_path()))

    targets = {t["TargetID"]: t["Name"] for t in rules["TARGET"]}
    eig_names = {e["EigID"]: e["Name"] for e in rules["EIGENSCHAP"]}

    def cell(matrix: pd.DataFrame, eig: str, target: str):
        try:
            return jsonable(matrix.at[eig, target])
        except (KeyError, ValueError):
            return None

    criteria: dict[str, list[dict]] = {name: [] for name in results}
    for h in rules["HEEFT"]:
        if h["Weight"] == 0:
            continue
        target = targets.get(h["TargetID"])
        eig = eig_names.get(h["EigID"], str(h["EigID"]))
        if target is None:
            continue
        passed = cell(scoring_m, eig, target)
        criteria.setdefault(target, []).append({
            "parameter": eig,
            "value": jsonable(scores.get(eig)),
            "unit": TARGET_UNITS.get(eig),
            "weight": h["Weight"],
            "min": h["Min"],
            "max": h["Max"],
            "passed": passed,  # 1 pass, 0 fail, -1 no value (or no limits)
            "spec_type": cell(spec_m, eig, target),
            "distance_pct": cell(dist_m, eig, target),
            "distance_abs": cell(abs_m, eig, target),
        })

    return {
        "scores": jsonable(results),
        "coverage": jsonable(coverage),
        "flags": jsonable(evaluate_flags(wide, str(paths.rules_db_path()))),
        "plausibility": jsonable(check_plausibility(scores)),
        "criteria": criteria,
        "input": {k: jsonable(v) for k, v in scores.items()},
    }


# ── Per document ────────────────────────────────────────────────────────────

def run_document(pdf_path: str, document_id: str, filename: str, api_key: str | None,
                 progress: Progress, rules: dict) -> dict:
    """Stages 1-7 for one PDF: page selection through per-sample matching."""
    doc: dict = {"document_id": document_id, "filename": filename, "error": None}
    events: list[dict] = []

    def telemetry(stage, event_type, label, metadata=None, duration_ms=None):
        events.append({
            "stage": stage, "event_type": event_type, "label": label,
            "metadata": jsonable(metadata or {}),
            "duration_ms": None if duration_ms is None else int(duration_ms),
        })

    # 1. Page selection. With no saved selection the backend processes the
    # default selection (routes/documents.py process_document).
    progress(f"{filename}: classifying pages")
    started = time.perf_counter()
    page_meta = extract_page_metadata(pdf_path)
    selected = default_selected_pages(page_meta)
    doc["pages"] = page_meta
    doc["selected_pages"] = selected
    telemetry("page_selection", "decision", "Default page selection",
              {"page_count": len(page_meta), "selected": selected},
              (time.perf_counter() - started) * 1000)

    # 2-5. Extraction (services/pipeline.py: process_generic_report)
    progress(f"{filename}: extracting")
    trace: dict = {}
    started = time.perf_counter()
    extracted_df = None
    with captured() as cap:
        try:
            extracted_df = process_generic_report(
                pdf_path, api_key=api_key, telemetry=telemetry,
                selected_pages=selected or None, trace=trace,
            )
        except Exception as exc:
            doc["error"] = f"{type(exc).__name__}: {exc}"
    doc["extraction_ms"] = int((time.perf_counter() - started) * 1000)
    doc["extraction_log"] = cap["stdout"] + cap["log"]
    doc["trace"] = jsonable(trace)
    doc["events"] = events

    if extracted_df is None:
        doc["stored_rows"] = []
        doc["samples"] = []
        return doc

    raw_records = extracted_df.to_dict(orient="records") if not extracted_df.empty else []
    doc["extracted_rows"] = records(extracted_df)
    doc["stored_rows"] = [
        {"document_id": document_id, **row} for row in stored_extraction_rows(raw_records)
    ]
    doc["samples"] = []
    doc["ai_check"] = _ai_check(doc, trace, raw_records, api_key, progress, filename)
    if extracted_df.empty:
        return doc

    # 6. Per-sample matching (services/pipeline.py per-sample loop)
    min_confidence = match_min_confidence()
    inputs = list(iter_sample_inputs(extracted_df))
    for index, (sample_id, extracted_list) in enumerate(inputs, start=1):
        progress(f"{filename}: matching sample {index}/{len(inputs)}")
        result = _match(extracted_list, min_confidence=min_confidence)
        result["sample_id"] = sample_id
        # This document's values on their own. On the live site they are
        # combined with any other document's rows for the same sample id.
        result["document_only_score"] = score_sample(result["values"], sample_id, rules)
        doc["samples"].append(result)
    return doc


def _ai_check(doc: dict, trace: dict, raw_records: list[dict], api_key: str | None,
              progress: Progress, filename: str) -> dict:
    """Why the backend would run an AI check on this document, and, when the
    run has Gemini on, the check itself. Advice only: nothing here feeds the
    values above (backend: services/ai_checks.py)."""
    routes = [e["label"] for e in doc["events"]
              if e["stage"] == "parser_route" and e["event_type"] == "route"]
    names = [r.get("parameter") for r in raw_records]
    fmt = trace.get("format") or "unknown"
    out: dict = {
        # Every document counts as new here; the backend remembers fingerprints.
        "reasons": ai_crosscheck.crosscheck_reasons(routes, raw_records, fingerprint_is_new=False),
        "fingerprint": ai_crosscheck.layout_fingerprint(fmt, names),
        "unknown_names": ai_crosscheck.unknown_names(names),
        "result": None,
        "error": None,
    }
    if not api_key:
        return out
    progress(f"{filename}: AI cross-check")
    pages = trace.get("pymupdf_pages") or []
    numbers = trace.get("selected_pages") or list(range(1, len(pages) + 1))
    with captured() as cap:
        try:
            out["result"] = jsonable(ai_crosscheck.run_crosscheck(
                [pages[n - 1] for n in numbers if n <= len(pages)], raw_records, numbers, api_key,
            ))
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
    out["log"] = cap["stdout"] + cap["log"]
    return out


# ── Session ─────────────────────────────────────────────────────────────────

class _ScoreStore:
    """Replays scored_parameters writes for one user.

    Key is (sample, document); an upsert refreshes updated_at on every
    parameter of that document's row set, so a rewritten document moves to
    the end of the ORDER BY updated_at ASC that load_sample_scores uses.
    """

    def __init__(self) -> None:
        self.writes: dict[str, dict[str, dict]] = {}

    def upsert(self, sample_id: str, document_id: str, values: dict) -> None:
        by_doc = self.writes.setdefault(sample_id, {})
        by_doc.pop(document_id, None)
        by_doc[document_id] = values

    def load(self, sample_id: str) -> tuple[dict, dict]:
        rows, source = [], {}
        for document_id, values in self.writes.get(sample_id, {}).items():
            for parameter, value in values.items():
                rows.append({"parameter": parameter, "value": value})
                if value is not None or parameter not in source:   # as combine_stored_scores
                    source[parameter] = document_id
        return combine_stored_scores(rows), source


def run_session(documents: list[dict], *, use_llm: bool, progress: Progress) -> dict:
    """documents: [{document_id, filename, path}] in upload order."""
    rules = load_rules()
    with RUN_LOCK, llm_mode(use_llm) as api_key:
        started = time.perf_counter()
        result: dict = {
            "settings": {
                "use_llm": use_llm,
                "llm_key_available": bool(paths.gemini_key()),
                "llm_active": bool(api_key),
                "min_confidence": match_min_confidence(),
                "rules_db": str(paths.rules_db_path().relative_to(paths.PROJECT_ROOT))
                if paths.rules_db_path().is_relative_to(paths.PROJECT_ROOT) else str(paths.rules_db_path()),
            },
            "code_version": paths.code_version(),
        }

        store = _ScoreStore()
        docs = []
        for d in documents:
            doc = run_document(d["path"], d["document_id"], d["filename"], api_key, progress, rules)
            for sample in doc["samples"]:
                # upsert_sample_scores; the backend writes even an empty result
                if not sample["scoring_empty"]:
                    store.upsert(sample["sample_id"], doc["document_id"], sample["values"])
            docs.append(doc)
        result["documents"] = docs

        progress("merging")
        result["merge"] = _run_merge(docs, store)

        progress("scoring")
        result["samples"] = _final_samples(docs, result["merge"], store, rules)
        result["duration_ms"] = int((time.perf_counter() - started) * 1000)
    return result


def _run_merge(docs: list[dict], store: _ScoreStore) -> dict:
    """merger_service.pair_project, without the DB."""
    # get_extracted_params_for_project: ORDER BY document_id, sample_id, ep.id
    db_rows = [row for doc in docs for row in doc["stored_rows"]]
    db_rows = sorted(db_rows, key=lambda r: (r["document_id"], r["sample_id"]))
    if not db_rows:
        return {"document_samples": [], "pairings": [], "wbo_only": [],
                "orphan_supplements": [], "failed_recoveries": []}

    groups = group_into_document_samples(db_rows)
    proposal = propose_pairings(groups)
    min_confidence = match_min_confidence()

    def orphan_entry(orphan) -> dict:
        ds = orphan.doc_sample
        return {"document_id": ds.document_id, "sample_id": ds.sample_id,
                "source_format": ds.source_format, "orphan_status": orphan.orphan_status,
                "grain_size_mapped": orphan.grain_size_mapped, "rescore": None}

    out: dict = {
        "document_samples": [
            {"document_id": g.document_id, "sample_id": g.sample_id,
             "source_format": g.source_format, "role": g.role, "row_count": len(g.rows),
             "meta": {r["parameter"]: r["value"] for r in g.rows if r["parameter"].startswith("__meta_")}}
            for g in groups
        ],
        "wbo_only": [orphan_entry(o) for o in proposal.wbo_only],
        "orphan_supplements": [],
        "failed_recoveries": [orphan_entry(o) for o in proposal.failed_recoveries],
        "pairings": [],
    }

    # _persist_orphan runs during propose, before approval scores the pairings.
    for orphan in proposal.orphan_supplements:
        entry = orphan_entry(orphan)
        if orphan.grain_size_mapped:
            ds = orphan.doc_sample
            entry["mapped_rows"] = jsonable(ds.rows)
            rescore = _match(ds.rows, min_confidence=min_confidence)
            entry["rescore"] = rescore
            if rescore["error"] is None and not rescore["scoring_empty"]:
                store.upsert(ds.sample_id, ds.document_id, rescore["values"])
        out["orphan_supplements"].append(entry)

    def reload(document_id: str, sample_id: str, role: str) -> list[dict]:
        return reloaded_param_rows(rows_for_role(
            [r for r in db_rows if r["document_id"] == document_id and r["sample_id"] == sample_id], role,
        ))

    for pairing in proposal.pairings:
        sample_id = merged_sample_id(pairing.wbo.sample_id, pairing.supplement.sample_id)
        wbo_rows = reload(pairing.wbo.document_id, pairing.wbo.sample_id, "wbo")
        supp_rows = reload(pairing.supplement.document_id, pairing.supplement.sample_id, "supplement")
        # rescore_merged_sample passes meta.get("supplement_format", ""), which
        # pair_project never sets, so it is always "".
        rebuilt = [{**r, "sample_id": sample_id} for r in rebuild_merged_rows(wbo_rows, supp_rows, "")]
        scored_at_propose = len(pairing.merged_rows) - len(pairing.overlap_records)
        entry = {
            "sample_id": sample_id,
            "display_name": pairing_display_name(pairing) or sample_id,
            "case": pairing.case,
            "match_key": jsonable(pairing.match_key),
            "wbo": {"document_id": pairing.wbo.document_id, "sample_id": pairing.wbo.sample_id,
                    "source_format": pairing.wbo.source_format},
            "supplement": {"document_id": pairing.supplement.document_id,
                           "sample_id": pairing.supplement.sample_id,
                           "source_format": pairing.supplement.source_format},
            "grain_size_source": pairing.grain_size_source,
            "overlaps": jsonable(pairing.overlap_records),
            "proposal_rows": jsonable(pairing.merged_rows),
            "rebuilt_rows": jsonable(rebuilt),
            "row_count_mismatch": len(rebuilt) != scored_at_propose,
            "match": None,
        }
        if rebuilt:
            match = _match(rebuilt, min_confidence=min_confidence)
            entry["match"] = match
            # _score_and_persist_sample writes under the WBO document
            if match["error"] is None and not match["scoring_empty"]:
                store.upsert(sample_id, pairing.wbo.document_id or pairing.supplement.document_id,
                             match["values"])
        out["pairings"].append(entry)
    return out


def _final_samples(docs: list[dict], merge: dict, store: _ScoreStore, rules: dict) -> list[dict]:
    """Every scored sample, scored as run_analysis scores it. `listed` says
    whether the live analysis page lists it: document-level samples an
    approved merge replaces are left out there (samples_hidden_by_merges)."""
    paired = {(p["wbo"]["document_id"], p["wbo"]["sample_id"]) for p in merge["pairings"]} | {
        (p["supplement"]["document_id"], p["supplement"]["sample_id"]) for p in merge["pairings"]
    }
    status: dict[str, str] = {}
    for key in ("wbo_only", "orphan_supplements", "failed_recoveries"):
        for o in merge[key]:
            status[o["sample_id"]] = o["orphan_status"]
    display: dict[str, str] = {p["sample_id"]: p["display_name"] for p in merge["pairings"]}
    documents_of: dict[str, list[str]] = {}
    for doc in docs:
        for sample in doc["samples"]:
            documents_of.setdefault(sample["sample_id"], []).append(doc["document_id"])

    hidden = samples_covered_by_merges(
        {sample_id: set(documents) for sample_id, documents in documents_of.items() if sample_id not in display},
        [{"wbo_document_id": p["wbo"]["document_id"], "wbo_sample_id": p["wbo"]["sample_id"],
          "supplement_document_id": p["supplement"]["document_id"],
          "supplement_sample_id": p["supplement"]["sample_id"]} for p in merge["pairings"]],
    )

    out = []
    for sample_id in store.writes:
        scores, source = store.load(sample_id)
        if not scores:
            continue  # run_analysis skips samples with no scored rows
        is_merged = sample_id in display
        in_pairing = any((d, sample_id) in paired for d in documents_of.get(sample_id, []))
        out.append({
            "sample_id": sample_id,
            "display_name": display.get(sample_id, sample_id),
            "kind": "merged" if is_merged else "document",
            "merge_status": "approved" if is_merged else status.get(sample_id, "standalone"),
            "part_of_pairing": in_pairing,
            "listed": sample_id not in hidden,
            "documents": list(store.writes[sample_id].keys()),
            "value_source": source,
            **score_sample(scores, sample_id, rules),
        })
    return out


# ── Truth-fed run ───────────────────────────────────────────────────────────

def truth_fed_document(doc: dict, truth_rows: list[dict], rules: dict) -> list[dict]:
    """Re-run matching and scoring for one document on its ground-truth rows.

    Matching is deterministic (alias table only), so any difference from the
    real per-document result comes from the extraction alone.
    """
    frame = pd.DataFrame(truth_rows, columns=["sample_id", "parameter", "value", "unit"])
    with RUN_LOCK, llm_mode(False):
        min_confidence = match_min_confidence()
        out = []
        for sample_id, rows in iter_sample_inputs(frame):
            result = _match(rows, min_confidence=min_confidence)
            result["sample_id"] = sample_id
            result["document_only_score"] = score_sample(result["values"], sample_id, rules)
            out.append(result)
    return out
