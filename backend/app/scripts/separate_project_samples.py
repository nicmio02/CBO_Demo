"""Separate samples that combine documents from different projects.

Before samples were scoped to a project (services/sample_identity.py), the same
lab sample name in two projects became one sample and their values were
combined. New processing keeps them apart; this script splits the samples that
were already combined, from the stored rows, without re-reading any PDF.

Documents are re-keyed newest first, so a combined sample keeps its id (and
its corrections, name and group) with its oldest project's documents, and the
newer projects' documents move to project-scoped samples. Every project of
a re-keyed document is then paired again, so its merges follow the new ids.

Usage:
    .venv/bin/python -m backend.app.scripts.separate_project_samples [--user USER_ID] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.database import get_conn  # noqa: E402
from backend.app.services.merger_service import pair_after_document_change  # noqa: E402
from backend.app.services.sample_identity import rekey_document_samples  # noqa: E402


def mixed_samples(conn, user_id: str | None) -> list[dict]:
    """Samples whose source documents sit in more than one project scope."""
    user_filter = "AND ss.user_id = %s" if user_id else ""
    return conn.execute(
        f"""
        SELECT ss.user_id, ss.sample_id,
               array_agg(DISTINCT COALESCE(d.project_id, '(no project)')) AS projects,
               array_agg(DISTINCT ss.document_id) AS documents
        FROM sample_sources ss
        JOIN documents d ON d.id = ss.document_id
        WHERE ss.sample_id NOT LIKE 'merged\\_%%' {user_filter}
        GROUP BY ss.user_id, ss.sample_id
        HAVING COUNT(DISTINCT COALESCE(d.project_id, '')) > 1
        ORDER BY ss.user_id, ss.sample_id
        """,
        [user_id] if user_id else [],
    ).fetchall()


def separate(user_id: str | None, dry_run: bool) -> int:
    with get_conn() as conn:
        mixed = mixed_samples(conn, user_id)
        for row in mixed:
            print(f"user {row['user_id']}  sample {row['sample_id']!r}  projects {sorted(row['projects'])}")
        if dry_run or not mixed:
            print(f"\n{len(mixed)} sample(s) combine projects{'' if dry_run else '; nothing to do'}")
            return 0

        documents = conn.execute(
            """
            SELECT DISTINCT d.user_id, d.id, d.project_id, d.created_at
            FROM documents d
            JOIN sample_sources ss ON ss.document_id = d.id AND ss.user_id = d.user_id
            WHERE ss.sample_id = ANY(%s::text[]) AND d.user_id = ANY(%s::text[])
            ORDER BY d.created_at DESC
            """,
            ([row["sample_id"] for row in mixed], sorted({row["user_id"] for row in mixed})),
        ).fetchall()
        rekeyed: dict[str, list[dict]] = {}
        for document in documents:
            changes = rekey_document_samples(conn, user_id=document["user_id"], document_id=document["id"])
            for old, new in changes.items():
                print(f"document {document['id']}: {old!r} -> {new!r}")
            rekeyed.setdefault(document["user_id"], []).append(document)
        for owner, owner_documents in rekeyed.items():
            paired = pair_after_document_change(
                conn, user_id=owner, document_ids=[d["id"] for d in owner_documents],
                project_ids=[d["project_id"] for d in owner_documents],
            )
            for project_id, counts in paired.items():
                print(f"user {owner}  project {project_id}: {counts['paired']} merge(s)")

        left = mixed_samples(conn, user_id)
    print(f"\n{len(mixed)} combined sample(s) found; {len(left)} still combine projects")
    return 1 if left else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--user", help="only this user's samples")
    parser.add_argument("--dry-run", action="store_true", help="list the combined samples, change nothing")
    args = parser.parse_args()
    return separate(args.user, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
