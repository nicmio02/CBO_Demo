"""Reprocessing a document must not destroy what the user set on its samples.

Needs a throwaway Postgres. Never point this at a real database: it truncates
every table it touches.

    docker run -d --name cbc-test-pg -e POSTGRES_PASSWORD=test \
        -e POSTGRES_DB=cbctest -p 55432:5432 postgres:16-alpine
    CBC_DATABASE_URL='postgresql://postgres:test@127.0.0.1:55432/cbctest?sslmode=disable' \
        .venv/bin/python -m pipeline.tests.test_reprocess_preserves_edits
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import (  # noqa: E402
    clear_document_analysis,
    get_conn,
    init_database,
    sweep_orphan_samples,
    update_sample_display_name,
    upsert_sample_scores,
    utc_now,
)

USER = "test-user"
DOC = "doc-1"
OTHER_DOC = "doc-2"
SAMPLE = "MV15 (S1)"
OTHER_SAMPLE = "MV99 (S1)"

GUARD = ("127.0.0.1", "localhost", "cbctest")


def _guard(settings) -> None:
    url = settings.database_url
    if not any(g in url for g in GUARD):
        raise SystemExit(f"refusing to run against {url.split('@')[-1]} - use a throwaway database")


def _reset(conn) -> None:
    for t in ("scored_parameters", "sample_sources", "samples", "extracted_parameters", "documents"):
        conn.execute(f"TRUNCATE {t} CASCADE")
    conn.commit()


def _seed_document(conn, document_id: str) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO documents (id, user_id, original_name, title, stored_path,
                               content_hash, file_size, status, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO NOTHING
        """,
        (document_id, USER, f"{document_id}.pdf", document_id, f"/tmp/{document_id}",
         f"hash-{document_id}", 1, "processed", now, now),
    )
    conn.commit()


def _scoring_df(value: float) -> pd.DataFrame:
    return pd.DataFrame([{"Lutum (fractie < 2um)": value}])


def _seed(conn, document_id: str, sample_id: str, value: float) -> None:
    upsert_sample_scores(
        conn, user_id=USER, document_id=document_id, sample_id=sample_id,
        display_name=sample_id, scoring_df=_scoring_df(value),
    )


def _sample_row(conn, sample_id: str):
    return conn.execute(
        "SELECT display_name, project_id FROM samples WHERE user_id = %s AND id = %s",
        (USER, sample_id),
    ).fetchone()


def main() -> int:
    settings = get_settings()
    _guard(settings)
    init_database(settings=settings)
    failures = 0

    with get_conn(settings) as conn:
        _reset(conn)
        _seed_document(conn, DOC)
        _seed_document(conn, OTHER_DOC)

        # A sample from our document, and one from a different document.
        _seed(conn, DOC, SAMPLE, 15.6)
        _seed(conn, OTHER_DOC, OTHER_SAMPLE, 9.9)

        # The user renames it and files it into a project.
        update_sample_display_name(
            conn, user_id=USER, sample_id=SAMPLE, display_name="Vak 12 noord",
        )
        conn.execute(
            "UPDATE samples SET project_id = %s WHERE user_id = %s AND id = %s",
            ("proj-abc", USER, SAMPLE),
        )
        conn.commit()
        before = _sample_row(conn, SAMPLE)
        print(f"user set        : display_name={before['display_name']!r} project_id={before['project_id']!r}")

        # Reprocess: clear, then re-persist the same sample with a new value.
        detached = clear_document_analysis(conn, user_id=USER, document_id=DOC)
        _seed(conn, DOC, SAMPLE, 16.2)
        sweep_orphan_samples(conn, user_id=USER, sample_ids=detached)

        after = _sample_row(conn, SAMPLE)
        if after is None:
            print("FAIL  the sample row was deleted by the reprocess")
            failures += 1
        else:
            print(f"after reprocess : display_name={after['display_name']!r} project_id={after['project_id']!r}")
            if after["display_name"] != "Vak 12 noord":
                print(f"FAIL  display_name overwritten: {after['display_name']!r}")
                failures += 1
            if after["project_id"] != "proj-abc":
                print(f"FAIL  project_id lost: {after['project_id']!r}")
                failures += 1

        # The new score must have landed.
        score = conn.execute(
            "SELECT value FROM scored_parameters WHERE user_id = %s AND sample_id = %s "
            "AND parameter = %s",
            (USER, SAMPLE, "Lutum (fractie < 2um)"),
        ).fetchone()
        if not score or abs(float(score["value"]) - 16.2) > 1e-9:
            print(f"FAIL  rescored value not persisted: {score}")
            failures += 1
        else:
            print("ok              : new score persisted (16.2)")

        # A sample belonging to another document must be untouched.
        if _sample_row(conn, OTHER_SAMPLE) is None:
            print("FAIL  a sample from another document was deleted (D4)")
            failures += 1
        else:
            print("ok              : other document's sample untouched")

        # A sample that genuinely disappears must still be cleaned up.
        _seed(conn, DOC, "GONE (S1)", 1.0)
        detached = clear_document_analysis(conn, user_id=USER, document_id=DOC)
        _seed(conn, DOC, SAMPLE, 16.2)          # SAMPLE returns, GONE does not
        sweep_orphan_samples(conn, user_id=USER, sample_ids=detached)
        if _sample_row(conn, "GONE (S1)") is not None:
            print("FAIL  a sample that vanished from the document was not swept")
            failures += 1
        else:
            print("ok              : vanished sample swept")

        # The inverse: a sample the user never renamed must still accept a new
        # machine-supplied name, or merged samples could never be renamed by the
        # merger and the flag would be a one-way trap.
        _seed(conn, DOC, "AUTO (S1)", 1.0)
        upsert_sample_scores(
            conn, user_id=USER, document_id=DOC, sample_id="AUTO (S1)",
            display_name="MV42 (S1)", scoring_df=_scoring_df(1.0),
        )
        auto = _sample_row(conn, "AUTO (S1)")
        if auto is None or auto["display_name"] != "MV42 (S1)":
            print(f"FAIL  un-renamed sample did not accept a new name: {auto}")
            failures += 1
        else:
            print("ok              : un-renamed sample still accepts a new name")

        _reset(conn)

    print("\n" + ("PASS  reprocess preserves user edits" if not failures else f"{failures} FAILURE(S)"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
