"""backend/app/scripts/rescore_samples.py must add the new canonicals to stored
samples without deleting or renaming anything.

Needs a throwaway Postgres. Never point this at a real database: it truncates
every table it touches.

    docker run -d --name cbc-test-pg -e POSTGRES_PASSWORD=test \
        -e POSTGRES_DB=cbctest -p 55432:5432 postgres:16-alpine
    CBC_DATABASE_URL='postgresql://postgres:test@127.0.0.1:55432/cbctest?sslmode=disable' \
        .venv/bin/python -m pipeline.tests.test_rescore_samples
"""
from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import (  # noqa: E402
    get_conn,
    init_database,
    load_sample_scores,
    replace_extracted_parameters,
    upsert_merge_sample,
    upsert_sample_scores,
)
from backend.app.scripts.rescore_samples import rescore  # noqa: E402
from pipeline.tests.test_reprocess_preserves_edits import USER, _guard, _reset, _seed_document  # noqa: E402

WBO, BW = "doc-wbo", "doc-bw"
WBO_SAMPLE, BW_SAMPLE, MERGED = "MV01 (S1)", "778728", "merged_mv01"

# A cut-down NorthHarbor MV01: Analytico WBO with gravimetric lutum and a laser
# series, and the Agro BemestingsWijzer reporting organische stof again.
WBO_ROWS = [
    ("Korrelgrootte < 2 µm, gravimetrisch", "19.4", "% (m/m) ds"),
    ("Korrelgrootte < 2 µm, laser", "12.6", "% min. delen"),
    ("Korrelgrootte < 63 µm", "83.9", "% min. delen"),
    ("Korrelgrootte < 2000 µm", "100", "% min. delen"),
    ("Organische stof", "7.1", "% (m/m) ds"),
    ("Gloeirest", "92.0", "% (m/m) ds"),
    ("Anorg. koolstof (CaCO3)", "15", "% (m/m) ds"),
]
BW_ROWS = [
    ("Organische stof", "11.3", "%"),
    ("CEC-bezetting", "100", "%"),
    ("Na-plantbeschikbaar", "316", "mg Na/kg"),
]


def _rows(sample_id: str, rows: list[tuple], source_format: str) -> list[dict]:
    return [{"sample_id": sample_id, "parameter": p, "value": v, "unit": u, "source_format": source_format}
            for p, v, u in rows]


def main() -> int:
    settings = get_settings()
    _guard(settings)
    init_database(settings=settings)
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    with get_conn(settings) as conn:
        _reset(conn)
        for doc in (WBO, BW):
            _seed_document(conn, doc)
        replace_extracted_parameters(conn, user_id=USER, document_id=WBO,
                                     rows=_rows(WBO_SAMPLE, WBO_ROWS, "analytico_new"))
        replace_extracted_parameters(conn, user_id=USER, document_id=BW,
                                     rows=_rows(BW_SAMPLE, BW_ROWS, "analytico_envelope"))
        # Scores as an older matcher left them: no DS-basis or new canonicals.
        old = pd.DataFrame([{"Lutum (fractie < 2um)": 24.9}])
        upsert_sample_scores(conn, user_id=USER, document_id=WBO, sample_id=WBO_SAMPLE,
                             display_name=WBO_SAMPLE, scoring_df=old)
        upsert_sample_scores(conn, user_id=USER, document_id=BW, sample_id=BW_SAMPLE,
                             display_name=BW_SAMPLE, scoring_df=pd.DataFrame([{"CEC": 229.0}]))
        upsert_merge_sample(
            conn, user_id=USER, sample_id=MERGED, display_name="Vak MV01", project_id="proj-1",
            merge_status="approved", source_document_ids=[WBO, BW],
            merge_metadata={"wbo_document_id": WBO, "wbo_sample_id": WBO_SAMPLE,
                            "supplement_document_id": BW, "supplement_sample_id": BW_SAMPLE},
        )
        upsert_sample_scores(conn, user_id=USER, document_id=WBO, sample_id=MERGED,
                             display_name="Vak MV01", scoring_df=old)
        conn.commit()
        samples_before = conn.execute("SELECT count(*) AS n FROM samples").fetchone()["n"]

    with contextlib.redirect_stdout(io.StringIO()):
        status = rescore(USER, dry_run=False)
    check(status == 0, "rescore reports no failures")

    with get_conn(settings) as conn:
        doc_scores = load_sample_scores(conn, USER, WBO_SAMPLE)
        merged_scores = load_sample_scores(conn, USER, MERGED)
        merged = conn.execute(
            "SELECT display_name, project_id, merge_status FROM samples WHERE user_id = %s AND id = %s",
            (USER, MERGED),
        ).fetchone()
        samples_after = conn.execute("SELECT count(*) AS n FROM samples").fetchone()["n"]

    check(doc_scores.get("Lutumgehalte (% ds)") == 19.4,
          f"document sample gains Lutumgehalte (% ds) 19.4 (got {doc_scores.get('Lutumgehalte (% ds)')})")
    check(doc_scores.get("Minerale Delen < 2um") == 12.6,
          f"document sample gains Minerale Delen < 2um 12.6 (got {doc_scores.get('Minerale Delen < 2um')})")
    check(merged_scores.get("Gehalte organische stof") == 9.2,
          f"merged sample scores the mean organische stof 9.2 (got {merged_scores.get('Gehalte organische stof')})")
    check(merged_scores.get("CEC bezetting totaal") == 100.0 and merged_scores.get("Natrium beschikbaar") == 316.0,
          "merged sample gains CEC bezetting totaal and Natrium beschikbaar from the supplement")
    check(merged is not None and (merged["display_name"], merged["project_id"], merged["merge_status"])
          == ("Vak MV01", "proj-1", "approved"),
          f"merged sample keeps its name, project and merge status (got {dict(merged) if merged else None})")
    check(samples_after == samples_before, f"no sample created or deleted ({samples_before} -> {samples_after})")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
