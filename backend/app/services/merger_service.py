"""
merger_service.py
-----------------
Project-level orchestration for the WBO ↔ supplement merge layer.

pair_project() pairs a project's reports (pipeline.sample_merger decides which
samples pair) and makes the stored samples match: merges it calls for are
built and scored, merges that no longer hold are removed, and the samples left
on their own get their status. It runs after every change to a project's
documents (pair_after_document_change) and from the merge API route.
"""

from __future__ import annotations

import logging

import psycopg

from backend.app.database import (
    clear_pairing_conflict_status,
    delete_merged_sample,
    get_extracted_params_for_project,
    list_merged_samples_for_document,
    list_pair_choices,
    list_project_merged_samples,
    load_sample_corrections,
    project_pairing_lock,
    replace_value_provenance,
    set_pair_choice,
    upsert_merge_sample,
    upsert_sample_scores,
)
from backend.app.services.sample_identity import lab_sample_name
from pipeline.orchestration import match_min_confidence, reloaded_param_rows
from pipeline.sample_merger import (
    MergeProposal,
    MergedPairing,
    OrphanSample,
    PairChoice,
    group_into_document_samples,
    map_bw_grain_size_for_orphan,
    merged_sample_id,
    pairing_display_name,
    propose_pairings,
    rebuild_merged_rows,
    rows_for_role,
)

logger = logging.getLogger(__name__)


# ── Public API ────────────────────────────────────────────────────────────

def pair_project(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
) -> dict:
    """Pair the project's reports and bring its samples in line with the result.

    Every merge the pairing calls for is (re)built from both reports and
    scored; a merged sample whose pairing no longer holds is removed, so its
    reports show again on their own. Samples keep their id, chosen name and
    group across runs. Safe to run at any time and as often as needed.

    Returns counts: paired, wbo_only, orphan_supplements, failed_recoveries,
    conflicts, and failed (pairings whose scoring failed).
    """
    with project_pairing_lock(conn, user_id=user_id, project_id=project_id):
        proposal, stored_ids = _project_proposal(conn, user_id=user_id, project_id=project_id)

        wanted: set[str] = set()
        failed = 0
        for pairing in proposal.pairings:
            sample_id = _write_pairing(conn, user_id=user_id, project_id=project_id,
                                       pairing=pairing, stored_ids=stored_ids)
            if sample_id is None:
                failed += 1
            else:
                wanted.add(sample_id)

        for existing in list_project_merged_samples(conn, user_id=user_id, project_id=project_id):
            if existing["id"] not in wanted:
                delete_merged_sample(conn, user_id=user_id, sample_id=existing["id"])

        clear_pairing_conflict_status(conn, user_id=user_id, sample_ids=[
            _stored_id(stored_ids, side.document_id, side.sample_id)
            for pairing in proposal.pairings for side in (pairing.wbo, pairing.supplement)
        ])
        for orphan in [*proposal.wbo_only, *proposal.orphan_supplements, *proposal.failed_recoveries]:
            _persist_orphan(conn, user_id=user_id, project_id=project_id, orphan=orphan,
                            stored_ids=stored_ids)
        conn.commit()

    return {
        "paired": len(wanted),
        "wbo_only": len(proposal.wbo_only),
        "orphan_supplements": len(proposal.orphan_supplements),
        "failed_recoveries": len(proposal.failed_recoveries),
        "conflicts": len(proposal.conflicts),
        "failed": failed,
    }


def _project_proposal(
    conn: psycopg.Connection, *, user_id: str, project_id: str,
) -> tuple[MergeProposal, dict[tuple[str, str], str]]:
    """Which samples of the project pair, with the user's choices applied.

    The merger pairs on the lab's sample names; a stored id may carry a
    project scope (sample_identity), so it gets the names and every sample it
    returns is mapped back to its stored id: (document, name) -> id.
    """
    stored_ids: dict[tuple[str, str], str] = {}
    named_rows = []
    for row in get_extracted_params_for_project(conn, user_id=user_id, project_id=project_id):
        name = lab_sample_name(row["sample_id"])
        stored_ids[(row["document_id"], name)] = row["sample_id"]
        named_rows.append({**row, "sample_id": name})
    choices = [
        PairChoice(
            wbo_document_id=row["wbo_document_id"],
            wbo_sample_id=lab_sample_name(row["wbo_sample_id"]),
            supplement_document_id=row["supplement_document_id"],
            supplement_sample_id=lab_sample_name(row["supplement_sample_id"]),
            choice=row["choice"],
        )
        for row in list_pair_choices(conn, user_id=user_id, project_id=project_id)
    ]
    return propose_pairings(group_into_document_samples(named_rows), choices), stored_ids


def _stored_id(stored_ids: dict[tuple[str, str], str], document_id: str, name: str) -> str:
    return stored_ids.get((document_id, name), name)


def project_pairing_overview(conn: psycopg.Connection, *, user_id: str, project_id: str) -> dict:
    """What pairs in the project and what is left over, for the pairing panel.

    Read-only: computed the way pair_project computes it, which every change
    to the project's documents or choices has already run.
    """
    proposal, stored_ids = _project_proposal(conn, user_id=user_id, project_id=project_id)
    titles = {
        row["id"]: row["title"]
        for row in conn.execute(
            "SELECT id, title FROM documents WHERE user_id = %s AND project_id = %s",
            (user_id, project_id),
        ).fetchall()
    }
    names = {
        row["id"]: row["display_name"]
        for row in conn.execute("SELECT id, display_name FROM samples WHERE user_id = %s", (user_id,)).fetchall()
    }

    def side(ds) -> dict:
        sample_id = _stored_id(stored_ids, ds.document_id, ds.sample_id)
        return {
            "document_id": ds.document_id,
            "document_title": titles.get(ds.document_id) or "",
            "sample_id": sample_id,
            "name": names.get(sample_id) or ds.sample_id,
        }

    pairings = []
    for pairing in proposal.pairings:
        wbo, supplement = side(pairing.wbo), side(pairing.supplement)
        merged_id = merged_sample_id(wbo["sample_id"], supplement["sample_id"])
        pairings.append({
            "sample_id": merged_id,
            "name": names.get(merged_id) or pairing_display_name(pairing),
            "manual": pairing.manual,
            "wbo": wbo,
            "supplement": supplement,
        })
    return {
        "pairings": pairings,
        "conflicts": [
            {"candidates": [{"wbo": side(c.wbo), "supplement": side(c.supplement)} for c in conflict.candidates]}
            for conflict in proposal.conflicts
        ],
        "unpaired_wbo": [side(o.doc_sample) for o in proposal.wbo_only],
        "unpaired_supplements": [
            side(o.doc_sample) for o in [*proposal.orphan_supplements, *proposal.failed_recoveries]
        ],
    }


def choose_pairing(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
    wbo: dict,
    supplement: dict,
    choice: str,
) -> dict:
    """Record the user's choice for two samples of the project and pair it again.

    `wbo` and `supplement` are {document_id, sample_id} with stored sample ids,
    as the overview lists them; choice is 'pair', 'separate' or 'auto'.
    Raises ValueError when either sample is not one the overview lists on
    that side.
    """
    overview = project_pairing_overview(conn, user_id=user_id, project_id=project_id)
    wbo_sides, supplement_sides = set(), set()
    for pairing in overview["pairings"]:
        wbo_sides.add((pairing["wbo"]["document_id"], pairing["wbo"]["sample_id"]))
        supplement_sides.add((pairing["supplement"]["document_id"], pairing["supplement"]["sample_id"]))
    for conflict in overview["conflicts"]:
        for candidate in conflict["candidates"]:
            wbo_sides.add((candidate["wbo"]["document_id"], candidate["wbo"]["sample_id"]))
            supplement_sides.add((candidate["supplement"]["document_id"], candidate["supplement"]["sample_id"]))
    wbo_sides |= {(s["document_id"], s["sample_id"]) for s in overview["unpaired_wbo"]}
    supplement_sides |= {(s["document_id"], s["sample_id"]) for s in overview["unpaired_supplements"]}
    if (wbo["document_id"], wbo["sample_id"]) not in wbo_sides:
        raise ValueError("Het WBO-monster hoort niet bij dit project.")
    if (supplement["document_id"], supplement["sample_id"]) not in supplement_sides:
        raise ValueError("Het aanvullende monster hoort niet bij dit project.")

    set_pair_choice(
        conn, user_id=user_id,
        wbo_document_id=wbo["document_id"], wbo_sample_id=wbo["sample_id"],
        supplement_document_id=supplement["document_id"], supplement_sample_id=supplement["sample_id"],
        choice=choice,
    )
    pair_project(conn, user_id=user_id, project_id=project_id)
    return project_pairing_overview(conn, user_id=user_id, project_id=project_id)


def _write_pairing(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
    pairing: MergedPairing,
    stored_ids: dict[tuple[str, str], str],
) -> str | None:
    """Score a pairing from both reports' stored rows and store it as an
    approved merged sample. Returns its id, or None when scoring failed (the
    reports then stay visible on their own)."""
    wbo_sample_id = _stored_id(stored_ids, pairing.wbo.document_id, pairing.wbo.sample_id)
    supplement_sample_id = _stored_id(stored_ids, pairing.supplement.document_id, pairing.supplement.sample_id)
    sample_id = merged_sample_id(wbo_sample_id, supplement_sample_id)
    display_name = pairing_display_name(pairing) or sample_id
    metadata = {
        "case": pairing.case,
        "manual": pairing.manual,
        "display_name": display_name,
        "wbo_document_id": pairing.wbo.document_id,
        "wbo_sample_id": wbo_sample_id,
        "supplement_document_id": pairing.supplement.document_id,
        "supplement_sample_id": supplement_sample_id,
        "match_key": {
            "point": pairing.match_key.point,
            "layer": pairing.match_key.layer,
        },
        "overlap_params": [
            {
                "param": o.param,
                "wbo_value": o.wbo_value, "wbo_unit": o.wbo_unit,
                "supplement_value": o.supplement_value, "supplement_unit": o.supplement_unit,
                "resolution": o.resolution,
            }
            for o in pairing.overlap_records
        ],
        "grain_size_source": pairing.grain_size_source,
        "wbo_duplicate_document_ids": pairing.wbo_duplicate_document_ids,
        "supplement_duplicate_document_ids": pairing.supplement_duplicate_document_ids,
    }
    # The sample row goes first: scoring would otherwise create it without
    # its project.
    upsert_merge_sample(
        conn,
        user_id=user_id,
        sample_id=sample_id,
        display_name=display_name,
        project_id=project_id,
        merge_status="approved",
        merge_metadata=metadata,
        source_document_ids=[pairing.wbo.document_id, pairing.supplement.document_id],
    )
    # Scored from the stored rows by the same function a value correction
    # uses, so a merge scores identically however it was last scored.
    if not rescore_merged_sample(conn, user_id=user_id, sample_id=sample_id,
                                 display_name=display_name, merge_metadata=metadata):
        logger.error("pair_project: scoring merged sample %s failed", sample_id)
        delete_merged_sample(conn, user_id=user_id, sample_id=sample_id)
        return None
    return sample_id


def _persist_orphan(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
    orphan: OrphanSample,
    stored_ids: dict[tuple[str, str], str],
) -> None:
    ds = orphan.doc_sample
    sample_id = _stored_id(stored_ids, ds.document_id, ds.sample_id)
    display_name = ds.sample_id
    metadata = {
        "document_id": ds.document_id,
        "source_format": ds.source_format,
        "orphan_status": orphan.orphan_status,
        "grain_size_mapped": orphan.grain_size_mapped,
    }
    upsert_merge_sample(
        conn,
        user_id=user_id,
        sample_id=sample_id,
        display_name=display_name,
        project_id=project_id,
        merge_status=orphan.orphan_status,
        merge_metadata=metadata,
        source_document_ids=[ds.document_id],
    )
    if orphan.grain_size_mapped:
        # Cases B–E orphan BemestingsWijzer: score solo using the
        # rough-mapped grain-size rows (§1.3 / OPEN #1(b)) instead of leaving
        # the original upload-time scores (unmapped BW labels) in place.
        _score_and_persist_sample(
            conn,
            user_id=user_id,
            document_id=ds.document_id,
            sample_id=sample_id,
            display_name=display_name,
            rows=ds.rows,
        )


def _score_and_persist_sample(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
    sample_id: str,
    display_name: str,
    rows: list[dict],
) -> bool:
    """
    Run matcher.match_parameters on rows and persist a non-empty result via
    upsert_sample_scores.

    Returns False only on a hard matching failure (exception) — an empty
    scoring result is not treated as an error, mirroring prior behaviour where
    the caller could still proceed without any scores being written.
    """
    from pipeline import matcher

    corrections = load_sample_corrections(conn, user_id, [sample_id]).get(sample_id)
    try:
        result = matcher.match_parameters(
            rows, min_confidence=match_min_confidence(), diagnostic=True,
            corrections=corrections,
        )
    except Exception as exc:
        logger.error("_score_and_persist_sample: matching failed for %s: %s", sample_id, exc)
        return False

    scoring_df = result[1] if isinstance(result, tuple) else result
    if document_id and not scoring_df.empty:
        upsert_sample_scores(
            conn,
            user_id=user_id,
            document_id=document_id,
            sample_id=sample_id,
            display_name=display_name,
            scoring_df=scoring_df,
        )
        replace_value_provenance(
            conn, user_id=user_id, document_id=document_id, sample_id=sample_id,
            diagnostic_df=result[0] if isinstance(result, tuple) else None,
        )
    return True


def rescore_document_sample(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
    sample_id: str,
    display_name: str,
    merge_metadata: dict | None = None,
) -> bool:
    """Match one document's stored rows for a sample again and replace its
    scores, as processing does. An orphan BemestingsWijzer whose grain size was
    mapped is matched on the mapped rows, as the merge step scores it."""
    rows = _load_param_rows(conn, user_id, document_id, sample_id)
    if (merge_metadata or {}).get("grain_size_mapped"):
        rows = map_bw_grain_size_for_orphan(rows)
    return _score_and_persist_sample(
        conn, user_id=user_id, document_id=document_id, sample_id=sample_id,
        display_name=display_name, rows=[{**r, "sample_id": sample_id} for r in rows],
    )


def rescore_sample(conn: psycopg.Connection, *, user_id: str, sample_id: str) -> bool:
    """Score one sample again from its stored rows, e.g. after a value
    correction changed: an approved merge from both of its reports, any other
    sample once per source document (oldest link first, as it was processed).

    Returns False when the sample does not exist or any matching fails.
    """
    sample = conn.execute(
        "SELECT display_name, merge_status, merge_metadata FROM samples WHERE user_id = %s AND id = %s",
        (user_id, sample_id),
    ).fetchone()
    if sample is None:
        return False
    meta = sample["merge_metadata"] or {}
    if sample["merge_status"] == "approved":
        return rescore_merged_sample(conn, user_id=user_id, sample_id=sample_id,
                                     display_name=sample["display_name"], merge_metadata=meta)
    documents = [
        row["document_id"] for row in conn.execute(
            "SELECT document_id FROM sample_sources WHERE user_id = %s AND sample_id = %s "
            "ORDER BY created_at, document_id",
            (user_id, sample_id),
        ).fetchall()
    ]
    ok = bool(documents)
    for document_id in documents:
        ok = rescore_document_sample(conn, user_id=user_id, document_id=document_id, sample_id=sample_id,
                                     display_name=sample["display_name"], merge_metadata=meta) and ok
    return ok


def rescore_merged_sample(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_id: str,
    display_name: str,
    merge_metadata: dict,
) -> bool:
    """Rebuild a merged sample from both documents' stored rows and score it
    under its WBO document.

    Returns False when either side's rows are gone (the pairing no longer
    holds) or matching fails.
    """
    meta = merge_metadata
    wbo_rows = _load_param_rows(conn, user_id, meta.get("wbo_document_id"), meta.get("wbo_sample_id"), "wbo")
    supp_rows = _load_param_rows(conn, user_id, meta.get("supplement_document_id"),
                                 meta.get("supplement_sample_id"), "supplement")
    if not wbo_rows or not supp_rows:
        return False
    rows = [
        {**r, "sample_id": sample_id}
        for r in rebuild_merged_rows(wbo_rows, supp_rows, meta.get("supplement_format", ""))
    ]
    return _score_and_persist_sample(
        conn, user_id=user_id, document_id=meta["wbo_document_id"], sample_id=sample_id,
        display_name=display_name, rows=rows,
    )


def separate_merged_sample(conn: psycopg.Connection, *, user_id: str, sample_id: str) -> bool:
    """Undo a merge: keep its two samples apart from now on and pair their
    projects again, which removes the merged sample. Deleting it outright
    would not last, since the next pairing would make it again.

    Returns False when the sample is not a merged sample.
    """
    row = conn.execute(
        "SELECT merge_metadata FROM samples WHERE user_id = %s AND id = %s", (user_id, sample_id),
    ).fetchone()
    meta = (row["merge_metadata"] or {}) if row else {}
    if not meta.get("wbo_document_id"):
        return False
    set_pair_choice(
        conn, user_id=user_id,
        wbo_document_id=meta["wbo_document_id"], wbo_sample_id=meta["wbo_sample_id"],
        supplement_document_id=meta["supplement_document_id"],
        supplement_sample_id=meta["supplement_sample_id"],
        choice="separate",
    )
    projects = conn.execute(
        "SELECT project_id FROM documents WHERE user_id = %s AND id = ANY(%s::text[])",
        (user_id, [meta["wbo_document_id"], meta["supplement_document_id"]]),
    ).fetchall()
    pair_after_document_change(
        conn, user_id=user_id,
        document_ids=[meta["wbo_document_id"], meta["supplement_document_id"]],
        project_ids=[row["project_id"] for row in projects],
    )
    # A merge whose documents left every project is not touched by pairing.
    delete_merged_sample(conn, user_id=user_id, sample_id=sample_id)
    conn.commit()
    return True


def pair_after_document_change(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_ids: list[str],
    project_ids: list[str | None],
) -> dict[str, dict]:
    """Pair every project a change to some documents touched, once each.

    Pass the documents' projects before and after the change (a reprocess or
    delete: the same one; a move: both). A document outside any project, or
    deleted, takes part in no pairing, so merges built from it are removed.
    Call after the documents' own samples are written and before the orphan
    sweep, so merges that still hold keep their samples. Returns the counts
    per project paired.
    """
    counts = {
        project_id: pair_project(conn, user_id=user_id, project_id=project_id)
        for project_id in dict.fromkeys(p for p in project_ids if p)
    }
    in_project = {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM documents WHERE user_id = %s AND id = ANY(%s::text[]) AND project_id IS NOT NULL",
            (user_id, list(document_ids)),
        ).fetchall()
    }
    for document_id in document_ids:
        if document_id not in in_project:
            for sample_id in list_merged_samples_for_document(conn, user_id=user_id, document_id=document_id):
                delete_merged_sample(conn, user_id=user_id, sample_id=sample_id)
    conn.commit()
    return counts


def _load_param_rows(
    conn: psycopg.Connection, user_id: str, document_id: str | None, sample_id: str | None,
    role: str | None = None,
) -> list[dict]:
    """Extracted parameter rows for one sample of one document; with `role`,
    only that report's rows when a combined PDF stores both."""
    if not document_id or not sample_id:
        return []
    rows = conn.execute(
        """
        SELECT parameter, value, unit, source_format FROM extracted_parameters
        WHERE user_id = %s AND document_id = %s AND sample_id = %s
        """,
        (user_id, document_id, sample_id),
    ).fetchall()
    if role:
        rows = rows_for_role(rows, role)
    return reloaded_param_rows(rows)
