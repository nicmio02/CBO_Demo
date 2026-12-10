"""Re-match every stored sample against the current matcher.

Canonicals added for the CBO_rules.db norms (DS-basis grain size, minerale
delen < x, Fosfor voorraad, CEC bezetting, natrium/zink/koper beschikbaar) and
the averaging of organische stof between labs only reach samples processed
before that change once their stored extraction rows are matched again. This
does that without re-reading any PDF and without deleting anything:

  1. every (document, sample) in extracted_parameters is matched again and its
     scores are replaced through upsert_sample_scores, as processing does; an
     orphan BemestingsWijzer whose grain size was mapped is matched on the
     mapped rows, as the merge step scores it;
  2. every approved merged sample is rebuilt from its merge_metadata and scored
     again under its WBO document, as pairing the project does.

It deliberately does not reprocess documents: that re-reads every PDF and
pairs each project again, which removes merges whose pairing no longer holds.

Values that also need the parser changes (pH-CaCl2 on Analytico WBOs,
N-leverend vermogen on BemestingsWijzer reports) are not in the stored rows, so
a rescore cannot add them. Documents of those formats are listed at the end.

Usage:
    .venv/bin/python -m backend.app.scripts.rescore_samples [--user USER_ID] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.database import get_conn  # noqa: E402
from backend.app.services.merger_service import rescore_document_sample, rescore_merged_sample  # noqa: E402
from backend.app.services.sample_identity import lab_sample_name  # noqa: E402

# Formats whose stored rows predate a parser fix that adds scored values.
REPARSE_FORMATS = {"analytico_new", "analytico_envelope", "bemestingswijzer", "bemestingswijzer_standalone"}


def _metadata(value) -> dict:
    if isinstance(value, dict):
        return value
    return json.loads(value or "{}")


def rescore(user_id: str | None, dry_run: bool) -> int:
    failures = 0
    with get_conn() as conn:
        user_filter, params = ("WHERE ep.user_id = %s", [user_id]) if user_id else ("", [])
        document_samples = conn.execute(
            f"""
            SELECT DISTINCT ep.user_id, ep.document_id, ep.sample_id, ep.source_format,
                   s.merge_metadata
            FROM extracted_parameters ep
            LEFT JOIN samples s ON s.id = ep.sample_id AND s.user_id = ep.user_id
            {user_filter}
            ORDER BY ep.user_id, ep.document_id, ep.sample_id
            """,
            params,
        ).fetchall()

        reparse: set[tuple[str, str]] = set()
        done: set[tuple[str, str, str]] = set()   # a combined PDF lists a sample once per format
        for row in document_samples:
            if row["source_format"] in REPARSE_FORMATS:
                reparse.add((row["user_id"], row["document_id"]))
            key = (row["user_id"], row["document_id"], row["sample_id"])
            if key in done:
                continue
            done.add(key)
            print(f"document {row['document_id']} sample {row['sample_id']}")
            if not dry_run and not rescore_document_sample(
                conn, user_id=row["user_id"], document_id=row["document_id"],
                sample_id=row["sample_id"], display_name=lab_sample_name(row["sample_id"]),
                merge_metadata=_metadata(row["merge_metadata"]),
            ):
                failures += 1

        user_filter = "AND user_id = %s" if user_id else ""
        merged = conn.execute(
            f"""
            SELECT user_id, id, display_name, merge_metadata FROM samples
            WHERE merge_status = 'approved' {user_filter}
            ORDER BY user_id, id
            """,
            [user_id] if user_id else [],
        ).fetchall()
        for row in merged:
            print(f"merged sample {row['id']} ({row['display_name']})")
            if not dry_run and not rescore_merged_sample(
                conn, user_id=row["user_id"], sample_id=row["id"],
                display_name=row["display_name"], merge_metadata=_metadata(row["merge_metadata"]),
            ):
                failures += 1

    print(f"\n{len(done)} document samples and {len(merged)} merged samples "
          f"{'would be ' if dry_run else ''}re-matched; {failures} failed")
    if reparse:
        print("\nThese documents need a reprocess from the site to gain pH-CaCl2 / N-leverend vermogen.")
        for owner, document_id in sorted(reparse):
            print(f"  user {owner}  document {document_id}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--user", help="only this user's samples")
    parser.add_argument("--dry-run", action="store_true", help="list what would be re-matched, write nothing")
    args = parser.parse_args()
    return rescore(args.user, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
