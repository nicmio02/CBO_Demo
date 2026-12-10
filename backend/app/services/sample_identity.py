"""Which stored sample a lab's sample name belongs to.

A sample used to be identified by the lab's sample name alone (per account), so
"MV01 (S1)" in two projects became one sample and their values were combined.
A sample is now one lab name within one project:

- the same name within one project still combines (a WBO and its BW, a
  re-issued report);
- the same name in another project is a separate sample;
- existing samples keep their ids, so nothing has to be migrated.

A name keeps its plain id ("MV01 (S1)") while no other project uses it. When
another project already does, the sample gets a project-scoped id: the name
plus "@" and eight hex characters derived from the project ("MV01 (S1)@3f9a0c12").
The screen shows the name (display_name); only stored rows carry the id.
Documents without a project share one scope, as before.

Who "owns" a plain id is decided by its oldest source document other than the
one being processed. So reprocessing reuses a document's samples, and when two
projects' documents share a legacy sample, the newer one moves to a scoped id.
"""

from __future__ import annotations

import hashlib
import re
from typing import Iterable

import pandas as pd
import psycopg

_SCOPE_SUFFIX_RE = re.compile(r"@[0-9a-f]{8}$")


def scoped_sample_id(lab_name: str, project_id: str | None) -> str:
    """The project-scoped id for a lab name (deterministic)."""
    token = hashlib.sha1(f"project:{project_id or ''}".encode("utf-8")).hexdigest()[:8]
    return f"{lab_name}@{token}"


def lab_sample_name(sample_id: str | None) -> str | None:
    """The lab's sample name behind a stored id (the id itself when unscoped)."""
    if not sample_id:
        return sample_id
    return _SCOPE_SUFFIX_RE.sub("", str(sample_id))


def _same_scope(a: str | None, b: str | None) -> bool:
    return (a or None) == (b or None)


def resolve_sample_ids(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
    project_id: str | None,
    lab_names: Iterable[str],
) -> dict[str, str]:
    """{lab name: stored sample id} for one document's samples.

    Per name, the first that applies:
      1. the project's scoped sample already exists (has a source): use it;
      2. no other document uses the plain id: the plain id;
      3. the plain id's oldest other source is in this project: the plain id;
      4. otherwise the scoped id (a new sample in this project).
    Run it before the document's old links are cleared, so rule 1 sees them.
    """
    names = list(dict.fromkeys(str(name) for name in lab_names if name not in (None, "")))
    if not names:
        return {}
    scoped = {name: scoped_sample_id(name, project_id) for name in names}
    rows = conn.execute(
        """
        SELECT ss.sample_id, ss.document_id, d.project_id
        FROM sample_sources ss
        JOIN documents d ON d.id = ss.document_id
        WHERE ss.user_id = %s AND ss.sample_id = ANY(%s::text[])
        ORDER BY d.created_at, d.id
        """,
        (user_id, names + list(scoped.values())),
    ).fetchall()
    sources: dict[str, list[dict]] = {}
    for row in rows:
        sources.setdefault(row["sample_id"], []).append(row)

    resolved: dict[str, str] = {}
    for name in names:
        if sources.get(scoped[name]):
            resolved[name] = scoped[name]
            continue
        others = [row for row in sources.get(name, []) if row["document_id"] != document_id]
        if not others or _same_scope(others[0]["project_id"], project_id):
            resolved[name] = name
        else:
            resolved[name] = scoped[name]
    return resolved


def names_in_use(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str | None,
    names: Iterable[str],
) -> set[str]:
    """The names a new document in this project would combine with: they
    already belong to a sample of another document in the same project (or,
    without a project, among the documents without one)."""
    resolved = resolve_sample_ids(
        conn, user_id=user_id, document_id="", project_id=project_id, lab_names=names,
    )
    if not resolved:
        return set()
    rows = conn.execute(
        "SELECT DISTINCT sample_id FROM sample_sources WHERE user_id = %s AND sample_id = ANY(%s::text[])",
        (user_id, list(set(resolved.values()))),
    ).fetchall()
    used = {row["sample_id"] for row in rows}
    return {name for name, sample_id in resolved.items() if sample_id in used}


def free_sample_name(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str | None,
    name: str,
    taken: set[str],
) -> str:
    """"MV01 (2)", "MV01 (3)", ...: the first that is neither in use in the
    project nor in `taken` (the other names of the same upload)."""
    number = 2
    while True:
        candidate = f"{name} ({number})"
        if candidate not in taken and not names_in_use(
            conn, user_id=user_id, project_id=project_id, names=[candidate],
        ):
            return candidate
        number += 1


def rekey_document_samples(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
) -> dict[str, str]:
    """Put a processed document's samples under the ids its current project
    calls for, from the stored rows (no PDF is read). Returns {old: new}.

    Used after a document moves to another project, and by the one-off
    separation of samples that already combine two projects. Merged samples
    are left to the caller, which pairs the projects involved afterwards
    (merger_service.pair_after_document_change). Corrections stay with the
    old id.
    """
    from backend.app.database import sweep_orphan_samples, upsert_sample_scores
    from backend.app.services.merger_service import rescore_document_sample

    document = conn.execute(
        "SELECT project_id FROM documents WHERE id = %s AND user_id = %s",
        (document_id, user_id),
    ).fetchone()
    if document is None:
        return {}
    stored = [
        row["sample_id"]
        for row in conn.execute(
            "SELECT DISTINCT sample_id FROM extracted_parameters WHERE user_id = %s AND document_id = %s",
            (user_id, document_id),
        ).fetchall()
    ]
    names = {sample_id: lab_sample_name(sample_id) for sample_id in stored}
    target = resolve_sample_ids(
        conn, user_id=user_id, document_id=document_id,
        project_id=document["project_id"], lab_names=names.values(),
    )
    changes = {old: target[name] for old, name in names.items() if target.get(name, old) != old}
    if not changes:
        return {}

    for old, new in changes.items():
        conn.execute(
            "UPDATE extracted_parameters SET sample_id = %s "
            "WHERE user_id = %s AND document_id = %s AND sample_id = %s",
            (new, user_id, document_id, old),
        )
        for table in ("scored_parameters", "value_provenance", "sample_sources"):
            conn.execute(
                f"DELETE FROM {table} WHERE user_id = %s AND document_id = %s AND sample_id = %s",
                (user_id, document_id, old),
            )
    conn.commit()

    for old, new in changes.items():
        name = names[old]
        # The sample row and its link first, as processing writes them even
        # when nothing matches; then the scores from the stored rows.
        upsert_sample_scores(
            conn, user_id=user_id, document_id=document_id, sample_id=new,
            display_name=name, scoring_df=pd.DataFrame(),
        )
        rescore_document_sample(
            conn, user_id=user_id, document_id=document_id, sample_id=new, display_name=name,
        )
    sweep_orphan_samples(conn, user_id=user_id, sample_ids=list(changes))
    conn.commit()
    return changes


def rekey_after_move(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_ids: list[str],
) -> dict[str, dict[str, str]]:
    """After processed documents moved project: re-key them, then every other
    document that shared a sample with them (which may now own it alone).
    Returns {document_id: {old: new}} for the documents that changed."""
    if not document_ids:
        return {}
    shared = [
        row["document_id"]
        for row in conn.execute(
            """
            SELECT DISTINCT other.document_id, d.created_at
            FROM sample_sources mine
            JOIN sample_sources other
              ON other.user_id = mine.user_id AND other.sample_id = mine.sample_id
            JOIN documents d ON d.id = other.document_id
            WHERE mine.user_id = %s AND mine.document_id = ANY(%s::text[])
              AND other.document_id <> ALL(%s::text[])
            ORDER BY d.created_at DESC
            """,
            (user_id, list(document_ids), list(document_ids)),
        ).fetchall()
    ]
    changed: dict[str, dict[str, str]] = {}
    for document_id in [*document_ids, *shared]:
        changes = rekey_document_samples(conn, user_id=user_id, document_id=document_id)
        if changes:
            changed[document_id] = changes
    return changed
