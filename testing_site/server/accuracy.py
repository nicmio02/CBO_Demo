"""Ground-truth grading and diffs against earlier runs for one stored run.

Computed on request, not stored, so an edit to the ground truth applies to
every run of that PDF.
"""
from __future__ import annotations

from testing_site.server import diffing, grading, ground_truth, runner, sessions


def compute(session_id: str, run_id: str, summary: dict, result: dict) -> dict:
    rules = runner.load_rules()
    sha_of = {d["document_id"]: d["sha256"] for d in summary["documents"]}

    documents = []
    for doc in result["documents"]:
        sha = sha_of.get(doc["document_id"])
        entry: dict = {"document_id": doc["document_id"], "filename": doc["filename"], "sha256": sha}

        truth = ground_truth.load(sha) if sha else None
        if truth:
            entry["ground_truth"] = {
                "reviewed_by": truth.get("reviewed_by"), "updated": truth.get("updated"),
                "extraction": grading.grade_extraction(doc["stored_rows"], truth),
                "matching": grading.grade_matching(doc, truth),
            }
            if doc.get("samples") is not None and not doc.get("error"):
                truth_samples = runner.truth_fed_document(
                    doc, ground_truth.truth_rows(truth, doc["stored_rows"]), rules,
                )
                entry["ground_truth"]["downstream"] = grading.downstream_impact(doc["samples"], truth_samples)

        previous = sessions.previous_run_with_pdf(sha, run_id) if sha else None
        if previous:
            try:
                prev_result = sessions.get_result(previous["session_id"], previous["run_id"])
                prev_doc_id = next(d["document_id"] for d in previous["documents"] if d["sha256"] == sha)
                prev_doc = next(d for d in prev_result["documents"] if d["document_id"] == prev_doc_id)
                entry["previous_run"] = {
                    "session_id": previous["session_id"], "run_id": previous["run_id"],
                    "code_version": prev_result.get("code_version"),
                    "settings": prev_result.get("settings"),
                    "diff": diffing.diff_document(prev_doc, doc),
                }
            except (KeyError, StopIteration):
                pass
        documents.append(entry)

    session_diff = None
    earlier = [r for r in sessions.list_runs(session_id)
               if r["status"] == "completed" and r["run_id"] < run_id]
    if earlier:
        try:
            prev = sessions.get_result(session_id, earlier[0]["run_id"])
            session_diff = {"run_id": earlier[0]["run_id"], "code_version": prev.get("code_version"),
                            "settings": prev.get("settings"), "diff": diffing.diff_session(prev, result)}
        except KeyError:
            pass

    return {"code_version": result.get("code_version"), "documents": documents,
            "session_previous_run": session_diff}
