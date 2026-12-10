"""Pair every project once under the current pairing rules.

Run once after deploying the automatic pairing. Merges made before it may
read pending_approval, and a project holding a duplicate or re-issued report
held two merged samples for one WBO sample; pairing each project again brings
them in line (the duplicate becomes a conflict for the user to settle on the
analysis page). From then on pairing runs on every document change.

Usage:
    .venv/bin/python -m backend.app.scripts.pair_all_projects [--user USER_ID] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.database import get_conn, list_project_merged_samples  # noqa: E402
from backend.app.services.merger_service import _project_proposal, pair_project  # noqa: E402


def pair_all(user_id: str | None, dry_run: bool) -> int:
    with get_conn() as conn:
        projects = conn.execute(
            "SELECT DISTINCT user_id, project_id FROM documents WHERE project_id IS NOT NULL"
            + (" AND user_id = %s" if user_id else "") + " ORDER BY user_id, project_id",
            [user_id] if user_id else [],
        ).fetchall()
        for row in projects:
            owner, project_id = row["user_id"], row["project_id"]
            before = len(list_project_merged_samples(conn, user_id=owner, project_id=project_id))
            if dry_run:
                proposal, _ids = _project_proposal(conn, user_id=owner, project_id=project_id)
                after, conflicts = len(proposal.pairings), len(proposal.conflicts)
            else:
                counts = pair_project(conn, user_id=owner, project_id=project_id)
                after, conflicts = counts["paired"], counts["conflicts"]
            print(f"user {owner}  project {project_id}: {before} merged sample(s) -> {after}, "
                  f"{conflicts} conflict(s)")
    print(f"\n{len(projects)} project(s) {'would be ' if dry_run else ''}paired")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--user", help="only this user's projects")
    parser.add_argument("--dry-run", action="store_true", help="report what would change, write nothing")
    args = parser.parse_args()
    return pair_all(args.user, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
