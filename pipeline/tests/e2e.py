"""End-to-end snapshot of the whole pipeline: upload, processing, pairing, analysis.

    CBC_DATABASE_URL='postgresql://postgres:test@127.0.0.1:55432/cbctest_e2e?sslmode=disable' \\
        .venv/bin/python -m pipeline.tests.e2e capture -o before.json [--all]
    .venv/bin/python -m pipeline.tests.e2e diff before.json after.json

Every report in pipeline/tests/corpus.py is uploaded into one project per
client folder and processed through the same route functions the API uses,
so automatic pairing runs as it does after a real upload. The snapshot holds
what a user sees afterwards: each document's status, parser routes and job
message, the samples and their pairings, and per sample the analysis (target
scores, coverage, flags, criteria, grain size, plausibility) and the values
of the data view. Database ids are replaced by file and sample names, so two
runs compare equal when the results are equal.

Timings are stored next to the results. `diff` exits 1 when any result
differs and prints the timings side by side without judging them, since they
vary between runs.

Needs a throwaway Postgres: the database must be local and its name start
with "cbctest", because every table in it is emptied first. No Gemini key is
used and AI checks and mail are off, so no report text leaves the machine.
Uploaded copies go to a temporary directory; the source PDFs are only read.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import logging
import os
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Set before the backend reads its settings. Empty values also stop
# load_dotenv from filling them in from backend/.env.
_UPLOADS = tempfile.TemporaryDirectory()
os.environ.update({
    "GEMINI_KEY": "", "GEMINI_API_KEY": "", "GOOGLE_API_KEY": "",
    "CBC_AI_CHECKS": "0",
    "CBC_SMTP_HOST": "",
    "CBC_DAILY_PROCESS_QUOTA": "0",
    "CBC_STORAGE_QUOTA_MB": "0",
    "CBC_UPLOAD_DIR": _UPLOADS.name,
    "CBC_EXTRACTION_DIR": _UPLOADS.name,
})

import fitz  # noqa: E402
from fastapi import UploadFile  # noqa: E402
from starlette.datastructures import Headers  # noqa: E402

from backend.app.api.deps import AuthContext  # noqa: E402
from backend.app.api.routes import analysis, documents, merge, projects  # noqa: E402
from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import get_conn, init_database, list_samples, samples_hidden_by_merges  # noqa: E402
from backend.app.models import AnalysisRequest, ProcessDocumentRequest, ProjectCreate  # noqa: E402
from backend.app.services.pipeline import process_document_job  # noqa: E402
from pipeline.tests.corpus import CORPUS, LARGE  # noqa: E402

USER = "e2e-user"
ME = AuthContext(user_id=USER)
ROUND = 6
# Fields that differ between runs without the results differing.
VOLATILE_KEYS = {"created_at", "updated_at", "started_at", "finished_at", "id"}


def _guard(url: str) -> None:
    parsed = urlparse(url)
    database = parsed.path.lstrip("/")
    if parsed.hostname not in ("127.0.0.1", "localhost") or not database.startswith("cbctest"):
        raise SystemExit(f"refusing to run against {parsed.hostname}/{database}: "
                         "use a local throwaway database whose name starts with cbctest")


def _empty_database(conn) -> None:
    tables = [r["tablename"] for r in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    ).fetchall()]
    if tables:
        conn.execute("TRUNCATE " + ", ".join(tables) + " CASCADE")
    conn.commit()


def _project_name(relative: str) -> str:
    """One project per client folder: sample_data/pdfs/<client>/... or sample_data/pdfs/<client>/..."""
    return Path(relative).parts[1]


class _Timer:
    def __init__(self) -> None:
        self.seconds = 0.0

    def __enter__(self):
        self._start = time.perf_counter()
        return self

    def __exit__(self, *exc) -> None:
        self.seconds = round(time.perf_counter() - self._start, 3)


def _upload(path: Path):
    with path.open("rb") as handle:
        upload = UploadFile(file=io.BytesIO(handle.read()), filename=path.name,
                            headers=Headers({"content-type": "application/pdf"}))
    return asyncio.run(documents.upload_document(file=upload, title=path.name, current_user=ME))


def _clean(value, labels: dict[str, str]):
    """Replace ids by names, drop volatile fields and round floats."""
    if isinstance(value, dict):
        return {labels.get(k, k): _clean(v, labels) for k, v in value.items() if k not in VOLATILE_KEYS}
    if isinstance(value, (list, tuple)):
        return [_clean(v, labels) for v in value]
    if isinstance(value, float):
        return round(value, ROUND)
    if isinstance(value, str):
        return labels.get(value, value)
    if isinstance(value, (datetime, date)):
        return None
    return value


def _side(side) -> str:
    return f"{side.document_title} :: {side.name}"


def _pairing(project_id: str) -> dict:
    overview = merge.get_project_pairing(project_id, current_user=ME)
    return {
        "pairings": sorted(f"{p.name}: {_side(p.wbo)} + {_side(p.supplement)}"
                           + (" (manual)" if p.manual else "") for p in overview.pairings),
        "conflicts": sorted(" | ".join(sorted(f"{_side(c.wbo)} + {_side(c.supplement)}" for c in conflict.candidates))
                            for conflict in overview.conflicts),
        "unpaired_wbo": sorted(_side(s) for s in overview.unpaired_wbo),
        "unpaired_supplements": sorted(_side(s) for s in overview.unpaired_supplements),
    }


def capture(include_large: bool, out: Path) -> None:
    settings = get_settings()
    _guard(settings.database_url)
    logging.disable(logging.CRITICAL)
    # Some reports carry colour profiles MuPDF cannot read; it says so on every
    # page, which buries the progress lines. The text is unaffected.
    fitz.TOOLS.mupdf_display_errors(False)
    init_database(settings=settings)
    with get_conn(settings) as conn:
        _empty_database(conn)

    timing: dict = {"documents": {}}
    process_seconds: dict[str, float] = {}

    def run_inline(job_id: str, owner_id: str, document_id: str) -> None:
        with _Timer() as timer, contextlib.redirect_stdout(io.StringIO()):
            process_document_job(job_id, owner_id, document_id)
        process_seconds[document_id] = timer.seconds

    # The worker queue is replaced by a synchronous call, so documents are
    # processed one after another in corpus order and every run pairs the same
    # way. The queue itself is covered by test_job_queue.
    documents.enqueue = run_inline

    entries = CORPUS + (LARGE if include_large else [])
    project_ids: dict[str, str] = {}
    document_labels: dict[str, str] = {}
    with _Timer() as total:
        for i, (relative, _route) in enumerate(entries, 1):
            path = PROJECT_ROOT / relative
            print(f"[{i}/{len(entries)}] {path.name}", file=sys.stderr, flush=True)
            project = _project_name(relative)
            if project not in project_ids:
                project_ids[project] = projects.create_user_project(ProjectCreate(name=project), current_user=ME).id
            with _Timer() as upload_timer:
                document = _upload(path)
            document_labels[document.id] = path.name
            documents.process_document(document.id, ProcessDocumentRequest(project_id=project_ids[project]),
                                       current_user=ME)
            timing["documents"][path.name] = {"upload_s": upload_timer.seconds,
                                              "process_s": process_seconds.get(document.id)}

        with get_conn(settings) as conn:
            samples = list_samples(conn, USER)
            hidden = samples_hidden_by_merges(conn, USER)
        project_names = {v: k for k, v in project_ids.items()}
        labels = dict(document_labels)
        labels.update(project_names)
        for sample in samples:
            labels[sample["id"]] = f"{project_names.get(sample.get('project_id'), '-')}/{sample['display_name']}"
        sample_ids = [s["id"] for s in samples]

        with _Timer() as analysis_timer:
            result = analysis.run_analysis(AnalysisRequest(sample_ids=sample_ids), user_id=USER)
            data = analysis.analysis_data(AnalysisRequest(sample_ids=sample_ids), user_id=USER)
    timing["analysis_s"] = analysis_timer.seconds
    timing["total_s"] = total.seconds

    results: dict = {"documents": {}, "projects": {}, "samples": {}}
    with get_conn(settings) as conn:
        for document_id, name in document_labels.items():
            row = conn.execute(
                """
                SELECT d.status, j.status AS job_status, j.message, j.error, r.summary
                FROM documents d
                LEFT JOIN processing_jobs j ON j.document_id = d.id
                LEFT JOIN processing_runs r ON r.job_id = j.id
                WHERE d.id = %s
                """,
                (document_id,),
            ).fetchone()
            summary = row["summary"] or {}
            events = conn.execute(
                """
                SELECT e.stage, e.label, e.metadata
                FROM processing_run_events e
                JOIN processing_runs r ON r.id = e.run_id
                WHERE r.document_id = %s AND e.stage IN ('format_detection', 'parser_route')
                ORDER BY e.created_at, e.id
                """,
                (document_id,),
            ).fetchall()
            results["documents"][name] = {
                "status": row["status"],
                "job_status": row["job_status"],
                "job_message": row["message"],
                "job_error": row["error"],
                "format_detected": [e["metadata"].get("format") for e in events if e["stage"] == "format_detection"],
                "format_warning": [e["metadata"].get("warning") for e in events if e["stage"] == "format_detection"],
                "parser_routes": [f"{e['label']}:{e['metadata'].get('format')}" for e in events
                                  if e["stage"] == "parser_route"],
                "selected_pages": summary.get("selected_pages"),
                "extracted_row_count": summary.get("extracted_row_count"),
                "matched_count": summary.get("total_matched_count"),
                "sample_count": summary.get("sample_count"),
            }
    for project, project_id in project_ids.items():
        results["projects"][project] = _pairing(project_id)
    for sample in samples:
        results["samples"][labels[sample["id"]]] = {
            "merge_status": sample.get("merge_status"),
            "documents": sorted(sample.get("document_titles") or []),
            "hidden_by_merge": sample["id"] in hidden,
        }
    for item in result.model_dump()["samples"]:
        results["samples"].setdefault(labels[item["sample_id"]], {})["analysis"] = _clean(item, labels)
    for item in data.model_dump()["samples"]:
        results["samples"].setdefault(labels[item["sample_id"]], {})["data"] = _clean(item, labels)

    results = _clean(results, labels)
    totals = {
        "documents": len(results["documents"]),
        "documents_not_processed": sum(1 for d in results["documents"].values() if d["status"] != "processed"),
        "samples": len(results["samples"]),
        "samples_analysed": sum(1 for s in results["samples"].values() if "analysis" in s),
        "pairings": sum(len(p["pairings"]) for p in results["projects"].values()),
        "target_scores": sum(len(s.get("analysis", {}).get("scores", {})) for s in results["samples"].values()),
    }
    snapshot = {"totals": totals, "results": results, "timing": timing}
    out.write_text(json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False, default=str))
    print(json.dumps({**totals, "total_s": timing["total_s"]}, indent=2))
    print(f"wrote {out}")


def _differences(before, after, path: str = ""):
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            sub = f"{path}/{key}"
            if key not in after:
                yield f"- {sub}"
            elif key not in before:
                yield f"+ {sub}"
            else:
                yield from _differences(before[key], after[key], sub)
    elif before != after:
        yield f"~ {path}: {json.dumps(before, ensure_ascii=False)[:120]} -> {json.dumps(after, ensure_ascii=False)[:120]}"


def diff(before_path: Path, after_path: Path) -> int:
    before = json.loads(before_path.read_text())
    after = json.loads(after_path.read_text())

    print(f"{'total':26} {'before':>10} {'after':>10}")
    for key in sorted(set(before["totals"]) | set(after["totals"])):
        b, a = before["totals"].get(key), after["totals"].get(key)
        print(f"{key:26} {str(b):>10} {str(a):>10}{'   <-- changed' if b != a else ''}")

    differences = list(_differences(before["results"], after["results"]))
    print(f"\nresult differences: {len(differences)}")
    for line in differences[:80]:
        print(f"  {line}")
    if len(differences) > 80:
        print(f"  ... and {len(differences) - 80} more")

    bt, at = before["timing"], after["timing"]
    print(f"\n{'timing (s)':48} {'before':>8} {'after':>8}")
    for name in sorted(set(bt["documents"]) | set(at["documents"])):
        b = (bt["documents"].get(name) or {}).get("process_s")
        a = (at["documents"].get(name) or {}).get("process_s")
        print(f"  {name[:46]:46} {str(b):>8} {str(a):>8}")
    print(f"  {'analysis':46} {bt['analysis_s']:>8} {at['analysis_s']:>8}")
    print(f"  {'total':46} {bt['total_s']:>8} {at['total_s']:>8}")
    return 1 if differences else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    cap = sub.add_parser("capture")
    cap.add_argument("--all", action="store_true", help="include the two very large reports")
    cap.add_argument("-o", "--out", type=Path, required=True)
    d = sub.add_parser("diff")
    d.add_argument("before", type=Path)
    d.add_argument("after", type=Path)
    args = parser.parse_args()
    if args.cmd == "capture":
        capture(args.all, args.out)
        return 0
    return diff(args.before, args.after)


if __name__ == "__main__":
    raise SystemExit(main())
