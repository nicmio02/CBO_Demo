"""The testing site's runner must produce what the backend would store and score.

Runs sample_data projects two ways and compares them:
  * testing_site.server.runner.run_session
  * the backend's own functions, stage by stage: page selection from
    services/pages.py, the matcher wrappers in services/pipeline.py, the SQL
    writers in database.py (against a connection that records the rows
    instead of storing them), merger_service's grouping, reload, rebuild and
    scoring, and the scoring input from routes/analysis.py.

    .venv/bin/python -m testing_site.tests.test_parity

Uses the synthetic lab PDFs in sample_data/pdfs/.
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
import warnings
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# The backend modules import cleanly without a database; nothing connects.
os.environ.setdefault("CBC_DATABASE_URL", "postgresql://parity@localhost/unused")
for _name in ("GEMINI_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
    os.environ.pop(_name, None)
warnings.filterwarnings("ignore")

from backend.app import database  # noqa: E402
from backend.app.api.routes import analysis  # noqa: E402
from backend.app.services import merger_service, pages  # noqa: E402
from backend.app.services import pipeline as backend_pipeline  # noqa: E402
from pipeline.cbc_rules import run_cbc  # noqa: E402
from pipeline.smart_parser_two_pass import process_generic_report  # noqa: E402
from testing_site.server import paths, runner  # noqa: E402

SAMPLE_DIR = PROJECT_ROOT / "sample_data" / "pdfs"
PROJECTS = {
    "North Harbor (Case B WBO+BW)": [
        "sample_data/pdfs/WBO_NorthHarbor_Analytico.pdf",
        "sample_data/pdfs/BW_NorthHarbor_BW02_Agro.pdf",
        "sample_data/pdfs/BW_NorthHarbor_BW04_Agro.pdf",
    ],
    "West Canal (AQUON Multi-Report)": [
        "sample_data/pdfs/WBO_WestCanal_AQUON.pdf",
    ],
}
USER = "parity-user"


class RecordingConn:
    """Stands in for a psycopg connection: records writes, answers one SELECT."""

    def __init__(self, select_rows=None):
        self.calls: list[tuple[str, tuple]] = []
        self._rows = list(select_rows or [])

    def execute(self, sql, params=()):
        self.calls.append((sql, tuple(params or ())))
        return self

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def commit(self):
        pass

    def inserted(self, table: str, width: int) -> list[tuple]:
        out = []
        for sql, params in self.calls:
            if f"INSERT INTO {table}" in sql:
                out.extend(tuple(params[i:i + width]) for i in range(0, len(params), width))
        return out


class BackendReplay:
    """scored_parameters as the backend writes and reads it."""

    def __init__(self):
        self.clock = 0
        self.rows: dict[tuple[str, str, str], tuple[int, float | None]] = {}

    def record(self, conn: RecordingConn):
        for user, sample, document, parameter, value, _c, _u in conn.inserted("scored_parameters", 7):
            self.clock += 1
            self.rows[(sample, document, parameter)] = (self.clock, value)

    def load(self, sample_id: str) -> dict:
        ordered = sorted(((t, p, v) for (s, _d, p), (t, v) in self.rows.items() if s == sample_id))
        conn = RecordingConn([{"parameter": p, "value": v} for _t, p, v in ordered])
        return database.load_sample_scores(conn, USER, sample_id)

    def samples(self) -> list[str]:
        return sorted({s for s, _d, _p in self.rows})


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def backend_project(files: list[Path], document_ids: list[str]) -> dict:
    replay = BackendReplay()
    extracted_rows: list[dict] = []
    min_confidence = backend_pipeline.match_min_confidence()

    for path, document_id in zip(files, document_ids):
        with quiet():
            selected = pages.default_selected_pages(pages.extract_page_metadata(str(path)))
            df = process_generic_report(str(path), api_key=None, selected_pages=selected or None)
        conn = RecordingConn()
        database.replace_extracted_parameters(
            conn, user_id=USER, document_id=document_id,
            rows=df.to_dict(orient="records") if not df.empty else [],
        )
        for doc, _user, sample, parameter, value, unit, source_format, _t in conn.inserted("extracted_parameters", 8):
            extracted_rows.append({"document_id": doc, "sample_id": sample, "parameter": parameter,
                                   "value": value, "unit": unit, "source_format": source_format})
        if df.empty:
            continue
        for sample_id, extracted_list in backend_pipeline.iter_sample_inputs(df):
            with quiet():
                result = backend_pipeline._match_parameters(
                    extracted_list, min_confidence=min_confidence,
                )
            scoring_df = result[1] if isinstance(result, tuple) else result
            conn = RecordingConn()
            database.upsert_sample_scores(conn, user_id=USER, document_id=document_id,
                                          sample_id=sample_id, display_name=sample_id, scoring_df=scoring_df)
            replay.record(conn)

    # pair_project, with get_extracted_params_for_project's ORDER BY
    project_rows = sorted(extracted_rows, key=lambda r: (r["document_id"], r["sample_id"]))
    proposal = merger_service.propose_pairings(merger_service.group_into_document_samples(project_rows))
    for orphan in proposal.orphan_supplements:
        if orphan.grain_size_mapped:
            conn = RecordingConn()
            with quiet():
                merger_service._score_and_persist_sample(
                    conn, user_id=USER, document_id=orphan.doc_sample.document_id,
                    sample_id=orphan.doc_sample.sample_id, display_name=orphan.doc_sample.sample_id,
                    rows=orphan.doc_sample.rows,
                )
            replay.record(conn)

    # pair_project scoring each pairing (rescore_merged_sample)
    pairings = {}
    for pairing in proposal.pairings:
        sample_id = merger_service.merged_sample_id(pairing.wbo.sample_id, pairing.supplement.sample_id)

        def reload(document_id, source_sample):
            stored = [{"parameter": r["parameter"], "value": r["value"], "unit": r["unit"]}
                      for r in project_rows if r["document_id"] == document_id and r["sample_id"] == source_sample]
            return merger_service._load_param_rows(RecordingConn(stored), USER, document_id, source_sample)

        rows = [{**r, "sample_id": sample_id} for r in merger_service.rebuild_merged_rows(
            reload(pairing.wbo.document_id, pairing.wbo.sample_id),
            reload(pairing.supplement.document_id, pairing.supplement.sample_id), "")]
        pairings[sample_id] = pairing.case
        if rows:
            conn = RecordingConn()
            with quiet():
                merger_service._score_and_persist_sample(
                    conn, user_id=USER, document_id=pairing.wbo.document_id,
                    sample_id=sample_id, display_name=sample_id, rows=rows,
                )
            replay.record(conn)

    # run_analysis
    scored = {}
    for sample_id in replay.samples():
        scores = replay.load(sample_id)
        if not scores:
            continue
        wide = analysis.build_cbc_input(scores, sample_id)
        results, *_rest = run_cbc(wide, str(paths.rules_db_path()))
        flags = analysis.evaluate_flags(wide, str(paths.rules_db_path()))
        scored[sample_id] = {"values": scores, "scores": results, "flags": flags}
    return {"extracted": extracted_rows, "pairings": pairings, "samples": scored}


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)))


def compare(name: str, rels: list[str]) -> int:
    files = [PROJECT_ROOT / rel for rel in rels]
    document_ids = [f"doc_{i}_{p.stem}" for i, p in enumerate(files)]
    expected = backend_project(files, document_ids)
    with quiet():
        actual = runner.run_session(
            [{"document_id": d, "filename": p.name, "path": str(p)} for p, d in zip(files, document_ids)],
            use_llm=False, progress=lambda _m: None,
        )

    failures = []
    actual_rows = [{k: r[k] for k in ("document_id", "sample_id", "parameter", "value", "unit", "source_format")}
                   for doc in actual["documents"] for r in doc["stored_rows"]]
    if actual_rows != expected["extracted"]:
        failures.append("stored extraction rows differ")
    actual_pairings = {p["sample_id"]: p["case"] for p in actual["merge"]["pairings"]}
    if actual_pairings != expected["pairings"]:
        failures.append(f"pairings differ: {actual_pairings} vs {expected['pairings']}")

    actual_samples = {s["sample_id"]: s for s in actual["samples"]}
    if set(actual_samples) != set(expected["samples"]):
        failures.append(f"scored samples differ: {sorted(actual_samples)} vs {sorted(expected['samples'])}")
    compared = 0
    for sample_id, exp in expected["samples"].items():
        got = actual_samples.get(sample_id)
        if not got:
            continue
        for parameter in set(exp["values"]) | set(got["input"]):
            compared += 1
            if not _same(exp["values"].get(parameter), got["input"].get(parameter)):
                failures.append(f"{sample_id} {parameter}: backend {exp['values'].get(parameter)} vs site {got['input'].get(parameter)}")
        for target, value in exp["scores"].items():
            compared += 1
            if not _same(value, got["scores"].get(target)):
                failures.append(f"{sample_id} score {target}: backend {value} vs site {got['scores'].get(target)}")
        for flag, value in exp["flags"].items():
            compared += 1
            if value != got["flags"].get(flag):
                failures.append(f"{sample_id} flag {flag}: backend {value} vs site {got['flags'].get(flag)}")

    ok = not failures
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {len(actual_rows)} rows, {len(actual_pairings)} pairing(s), "
          f"{len(expected['samples'])} samples, {compared} values and scores compared")
    for failure in failures[:15]:
        print(f"        {failure}")
    return 0 if ok else 1


def main() -> int:
    if not SAMPLE_DIR.exists():
        print("SKIP  sample_data/pdfs/ is not present")
        return 0
    print("Runner vs backend functions:")
    total = sum(compare(name, rels) for name, rels in PROJECTS.items())
    print("\n" + ("PASS  the testing site reproduces the backend" if not total else f"{total} FAILURE(S)"))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
