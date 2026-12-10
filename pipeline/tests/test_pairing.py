"""Pairing a project's reports in the database: names, reconciliation, choices.

Uses synthetic Case B rows (an Analytico WBO and a standalone
BemestingsWijzer), written as processing writes them, so it runs in seconds.
Needs a throwaway Postgres; never point it at a real database, it truncates
every table it touches.

    CBC_DATABASE_URL='postgresql://postgres:test@127.0.0.1:55432/cbctest?sslmode=disable' \
        .venv/bin/python -m pipeline.tests.test_pairing
"""
from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import (  # noqa: E402
    get_conn,
    init_database,
    replace_extracted_parameters,
    update_sample_display_name,
    upsert_sample_scores,
)
from fastapi import HTTPException  # noqa: E402

from backend.app.api.deps import AuthContext  # noqa: E402
from backend.app.api.routes.documents import process_document  # noqa: E402
from backend.app.api.routes.merge import set_project_pair_choice  # noqa: E402
from backend.app.api.routes.projects import create_user_loose_project  # noqa: E402
from backend.app.api.routes.samples import _listed_samples, delete_user_sample  # noqa: E402
from backend.app.models import PairChoiceIn  # noqa: E402
from backend.app.services.merger_service import pair_project  # noqa: E402
from pipeline.tests.test_reprocess_preserves_edits import USER, _guard, _reset, _seed_document  # noqa: E402

PROJECT = "proj-pairing"
WBO_DOC, BW_DOC = "doc-wbo", "doc-bw"

WBO_ROWS = [
    {"parameter": "Korrelgrootte < 2 µm, gravimetrisch", "value": "15.6", "unit": "% (m/m) ds"},
    {"parameter": "Organische stof", "value": "11.0", "unit": "% (m/m) ds"},
    {"parameter": "Koper", "value": "45", "unit": "mg/kg ds"},
]
BW_ROWS = [
    {"parameter": "Klei-humus (CEC)", "value": "229", "unit": "mmol+/kg"},
    {"parameter": "Fosfor bodemvoorraad (PAL)", "value": "31", "unit": "mg/kg"},
]


def _write_document(conn, document_id: str, source_format: str, samples: dict[str, list[dict]]) -> None:
    """Store a processed document as processing does: rows, sample and link."""
    _seed_document(conn, document_id)
    conn.execute("UPDATE documents SET project_id = %s WHERE id = %s", (PROJECT, document_id))
    replace_extracted_parameters(conn, user_id=USER, document_id=document_id, rows=[
        {**row, "sample_id": sample_id, "source_format": source_format}
        for sample_id, rows in samples.items() for row in rows
    ])
    conn.commit()
    for sample_id in samples:
        upsert_sample_scores(conn, user_id=USER, document_id=document_id, sample_id=sample_id,
                             display_name=sample_id, scoring_df=pd.DataFrame())


def _choose(wbo_sample: str, supplement_document: str, supplement_sample: str, choice: str):
    return set_project_pair_choice(PROJECT, PairChoiceIn(
        wbo={"document_id": WBO_DOC, "sample_id": wbo_sample},
        supplement={"document_id": supplement_document, "sample_id": supplement_sample},
        choice=choice,
    ), current_user=AuthContext(user_id=USER))


def _pair(conn) -> dict:
    with contextlib.redirect_stdout(io.StringIO()):
        return pair_project(conn, user_id=USER, project_id=PROJECT)


def _samples(conn) -> dict[str, dict]:
    return {
        row["id"]: row
        for row in conn.execute(
            "SELECT id, display_name, merge_status, merge_metadata FROM samples WHERE user_id = %s",
            (USER,),
        ).fetchall()
    }


def _merged(conn) -> list[dict]:
    return [s for s in _samples(conn).values() if (s["merge_metadata"] or {}).get("wbo_document_id")]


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
        conn.execute(
            "INSERT INTO projects (id, name, company_id, owner_user_id, created_by, created_at, updated_at) "
            "VALUES (%s, %s, NULL, %s, %s, now(), now()) ON CONFLICT DO NOTHING",
            (PROJECT, PROJECT, USER, USER),
        )
        conn.execute("DELETE FROM sample_pair_choices WHERE user_id = %s", (USER,))
        conn.commit()
        _write_document(conn, WBO_DOC, "analytico_new", {"BW_23-S1": WBO_ROWS, "BW_24-S1": WBO_ROWS})
        _write_document(conn, BW_DOC, "bemestingswijzer_standalone", {"BC BW-23-S1": BW_ROWS})

        _pair(conn)
        merged = _merged(conn)
        check(len(merged) == 1 and merged[0]["merge_status"] == "approved",
              f"the WBO and BW of point 23 pair into one approved sample ({[m['display_name'] for m in merged]})")

        # A name the user chose survives pairing the project again, on the
        # merged sample and on a WBO sample that stays on its own.
        update_sample_display_name(conn, user_id=USER, sample_id=merged[0]["id"], display_name="Vak 23 noord")
        update_sample_display_name(conn, user_id=USER, sample_id="BW_24-S1", display_name="Vak 24")
        conn.commit()
        _pair(conn)
        samples = _samples(conn)
        check(samples[merged[0]["id"]]["display_name"] == "Vak 23 noord",
              f"pairing again keeps the merged sample's chosen name (got {samples[merged[0]['id']]['display_name']})")
        check(samples["BW_24-S1"]["display_name"] == "Vak 24",
              f"pairing again keeps a standalone sample's chosen name (got {samples['BW_24-S1']['display_name']})")

        # The same BW in a second file pairs as before: the copy is set aside
        # and its sample stays hidden behind the merge.
        _write_document(conn, "doc-bw-copy", "bemestingswijzer_standalone", {"BC BW-23-S1": BW_ROWS})
        counts = _pair(conn)
        listed = {s.id for s in _listed_samples(conn, USER)}
        check(counts["paired"] == 1 and counts["conflicts"] == 0 and "BC BW-23-S1" not in listed,
              f"an identical copy of the BW is no conflict and its sample stays hidden ({counts})")
        conn.execute("DELETE FROM documents WHERE id = 'doc-bw-copy'")
        conn.commit()
        _pair(conn)

        # A re-issued BW with other values makes point 23 a conflict: the merge
        # is removed and both reports are flagged until the user picks.
        revised = [{**row, "value": "231"} if row["parameter"] == "Klei-humus (CEC)" else row for row in BW_ROWS]
        _write_document(conn, "doc-bw-v2", "bemestingswijzer_standalone", {"BC BW-23-S1": revised})
        counts = _pair(conn)
        samples = _samples(conn)
        check(counts["conflicts"] == 1 and counts["paired"] == 0 and not _merged(conn),
              f"a second BW for the same point is a conflict and nothing is merged ({counts})")
        check(samples["BW_23-S1"]["merge_status"] == samples["BC BW-23-S1"]["merge_status"] == "pairing_conflict",
              "the WBO and BW samples in the conflict are flagged")
        listed = {s.display_name for s in _listed_samples(conn, USER)}
        check({"BW_23-S1", "BC BW-23-S1"} <= listed,
              f"with the merge gone, the reports show on their own ({sorted(listed)})")

        # The user picks the re-issued report: point 23 pairs with it.
        overview = _choose("BW_23-S1", "doc-bw-v2", "BC BW-23-S1", "pair")
        merged = _merged(conn)
        check(len(merged) == 1 and merged[0]["merge_metadata"]["supplement_document_id"] == "doc-bw-v2"
              and merged[0]["merge_metadata"]["manual"] and not overview.conflicts,
              "picking a candidate pairs the WBO with that report and clears the conflict")
        # Handing the decision back to the matching restores the conflict.
        overview = _choose("BW_23-S1", "doc-bw-v2", "BC BW-23-S1", "auto")
        check(len(overview.conflicts) == 1 and not _merged(conn),
              "undoing the pick brings the conflict back")

        # Taking the re-issued report out of the project pairs point 23 again
        # and clears the conflict flag.
        conn.execute("UPDATE documents SET project_id = NULL WHERE id = 'doc-bw-v2'")
        conn.commit()
        counts = _pair(conn)
        samples = _samples(conn)
        check(counts["paired"] == 1 and len(_merged(conn)) == 1 and counts["conflicts"] == 0,
              f"with one BW left, point 23 pairs again ({counts})")
        check(samples["BW_23-S1"]["merge_status"] != "pairing_conflict",
              f"the conflict flag is cleared (got {samples['BW_23-S1']['merge_status']})")

        # A merge whose supplement left the project is removed.
        conn.execute("UPDATE documents SET project_id = NULL WHERE id = %s", (BW_DOC,))
        conn.commit()
        counts = _pair(conn)
        check(counts["paired"] == 0 and not _merged(conn),
              f"a merge whose BW left the project is removed ({counts})")
        check("BW_23-S1" in {s.id for s in _listed_samples(conn, USER)},
              "and its WBO sample is listed on its own again")

        # Keeping an automatic pair apart, and pairing by hand what the keys
        # do not match.
        conn.execute("UPDATE documents SET project_id = %s WHERE id = %s", (PROJECT, BW_DOC))
        conn.commit()
        _pair(conn)
        overview = _choose("BW_23-S1", BW_DOC, "BC BW-23-S1", "separate")
        check(not _merged(conn) and not overview.pairings,
              "keeping the pair apart removes the merge and it stays apart")
        _pair(conn)
        check(not _merged(conn), "pairing the project again respects the choice")
        overview = _choose("BW_24-S1", BW_DOC, "BC BW-23-S1", "pair")
        check([(m.wbo.sample_id, m.supplement.sample_id, m.manual) for m in overview.pairings]
              == [("BW_24-S1", "BC BW-23-S1", True)] and len(_merged(conn)) == 1,
              "a hand pairing of samples the keys do not match is merged")
        try:
            _choose("BC BW-23-S1", BW_DOC, "BW_24-S1", "pair")
            check(False, "a choice with the sides swapped is refused")
        except HTTPException as exc:
            check(exc.status_code == 400, "a choice with the sides swapped is refused")

        # Deleting a merged sample keeps its reports apart for good.
        delete_user_sample(_merged(conn)[0]["id"], current_user=AuthContext(user_id=USER))
        _pair(conn)
        check(not _merged(conn) and {"BW_24-S1", "BC BW-23-S1"} <= {s.id for s in _listed_samples(conn, USER)},
              "deleting a merged sample unpairs it and the next pairing does not bring it back")

        # A PDF is not processed without a project: it could never pair.
        _seed_document(conn, "doc-no-project")
        try:
            process_document("doc-no-project", None, current_user=AuthContext(user_id=USER))
            check(False, "processing a PDF without a project is refused")
        except HTTPException as exc:
            check(exc.status_code == 400, f"processing a PDF without a project is refused ({exc.detail})")

        # "Zonder project": every such upload gets its own project, marked
        # loose, even two in the same minute.
        me = AuthContext(user_id=USER)
        first, second = create_user_loose_project(current_user=me), create_user_loose_project(current_user=me)
        check(first.is_loose and second.is_loose and first.id != second.id and first.name != second.name
              and first.name.startswith("Losse upload "),
              f"each upload without a project gets its own loose project ({first.name!r}, {second.name!r})")

    print()
    print("PASS" if not failures else f"FAIL  {failures} check(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
