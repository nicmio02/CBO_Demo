"""Seed a local PostgreSQL database with synthetic companies, demo accounts,
and parsed samples from sample_data/pdfs/.

Usage:
    python scripts/seed_demo_db.py             # seed (idempotent)
    python scripts/seed_demo_db.py --if-empty  # only seed when no users exist yet

Demo logins created (local dev/evaluation only):
    User:  demo@example.com  / demo1234
    Admin: admin@example.com / admin1234
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import get_conn, init_database  # noqa: E402
from backend.app.security import hash_password  # noqa: E402
from backend.app.services.merger_service import refresh_project_pairings  # noqa: E402
from pipeline.matcher import match_parameters  # noqa: E402
from pipeline.orchestration import iter_sample_inputs, stored_extraction_rows, stored_score_values  # noqa: E402
from pipeline.smart_parser_two_pass import process_generic_report  # noqa: E402

SAMPLE_PDFS = [
    ("WBO_NorthHarbor_Analytico.pdf", "WBO North Harbor — Analytico", "prj-demo-nh"),
    ("BW_NorthHarbor_BW02_Agro.pdf", "BemestingsWijzer BW-02-S1 — Agro", "prj-demo-nh"),
    ("BW_NorthHarbor_BW04_Agro.pdf", "BemestingsWijzer BW-04-S1 — Agro", "prj-demo-nh"),
    ("WBO_WestCanal_AQUON.pdf", "WBO West Canal — AQUON", "prj-demo-wc"),
]


def seed(*, if_empty: bool = False) -> None:
    init_database()
    settings = get_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)

    with get_conn() as conn:
        if if_empty:
            row = conn.execute("SELECT COUNT(*) AS n FROM app_users").fetchone()
            if row and row["n"] > 0:
                print("Database already populated; skipping seed.")
                return

        # Companies
        conn.execute(
            """
            INSERT INTO companies (id, name, contact_name, contact_email, primary_color, secondary_color, accent_color, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            ("demo-co-delta", "Delta Dredging BV", "Sanne de Vries", "demo@example.com",
             "#236b38", "#174d2a", "#ffb13d", now, now),
        )
        conn.execute(
            """
            INSERT INTO companies (id, name, contact_name, contact_email, primary_color, secondary_color, accent_color, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            ("demo-co-cbc", "CBC Workspace", "CBC Admin", "admin@example.com",
             "#236b38", "#174d2a", "#ffb13d", now, now),
        )

        # Demo user + admin accounts
        conn.execute(
            """
            INSERT INTO app_users (id, username, email, display_name, password_hash, company_id, is_admin, status, org_role, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, FALSE, 'approved', 'owner', %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            ("demo-user", "demo", "demo@example.com", "Demo User", hash_password("demo1234"),
             "demo-co-delta", now, now),
        )
        conn.execute(
            """
            INSERT INTO app_users (id, username, email, display_name, password_hash, company_id, is_admin, status, org_role, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, TRUE, 'approved', 'owner', %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            ("demo-admin", "admin", "admin@example.com", "CBC Demo Admin", hash_password("admin1234"),
             "demo-co-cbc", now, now),
        )

        # Projects
        for prj_id, prj_name in [
            ("prj-demo-nh", "North Harbor Dredging (Phase 2)"),
            ("prj-demo-wc", "West Canal Maintenance 2026"),
        ]:
            conn.execute(
                """
                INSERT INTO projects (id, name, company_id, owner_user_id, created_by, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (prj_id, prj_name, "demo-co-delta", "demo-user", "demo-user", now, now),
            )

        # Parse synthetic PDFs through the real pipeline and store results
        pdf_dir = PROJECT_ROOT / "sample_data" / "pdfs"
        for idx, (filename, title, prj_id) in enumerate(SAMPLE_PDFS, start=1):
            src_pdf = pdf_dir / filename
            if not src_pdf.exists():
                continue
            doc_id = f"demo-doc-{idx:02d}"
            exists = conn.execute("SELECT 1 FROM documents WHERE id = %s", (doc_id,)).fetchone()
            if exists:
                continue

            dst_pdf = settings.upload_dir / f"{doc_id}_{filename}"
            shutil.copy2(src_pdf, dst_pdf)
            content_hash = hashlib.sha256(src_pdf.read_bytes()).hexdigest()

            conn.execute(
                """
                INSERT INTO documents (id, user_id, original_name, title, stored_path, content_hash, file_size, status, created_at, updated_at, project_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'processed', %s, %s, %s)
                """,
                (doc_id, "demo-user", filename, title, str(dst_pdf), content_hash,
                 src_pdf.stat().st_size, now, now, prj_id),
            )

            df = process_generic_report(str(dst_pdf))
            extracted = stored_extraction_rows(df.to_dict(orient="records"))
            for sid, param_rows in iter_sample_inputs(df):
                sample_id = f"{doc_id}:{sid}"
                conn.execute(
                    """
                    INSERT INTO samples (id, user_id, display_name, project_id, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (sample_id, "demo-user", sid, prj_id, now, now),
                )
                conn.execute(
                    """
                    INSERT INTO sample_sources (sample_id, user_id, document_id, created_at)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (sample_id, "demo-user", doc_id, now),
                )
                for row in [r for r in extracted if r["sample_id"] == sid]:
                    conn.execute(
                        """
                        INSERT INTO extracted_parameters (document_id, user_id, sample_id, parameter, value, unit, created_at, source_format)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (doc_id, "demo-user", sample_id, row["parameter"], row["value"],
                         row["unit"], now, row["source_format"]),
                    )
                scoring_df = match_parameters(param_rows)
                for param, val in stored_score_values(scoring_df).items():
                    conn.execute(
                        """
                        INSERT INTO scored_parameters (user_id, sample_id, document_id, parameter, value, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT DO NOTHING
                        """,
                        ("demo-user", sample_id, doc_id, param, val, now, now),
                    )
        conn.commit()

    # Run automatic WBO+BW pairing for North Harbor
    try:
        refresh_project_pairings("demo-user", "prj-demo-nh")
    except Exception as exc:
        print(f"Note: pairing refresh skipped ({exc})")

    print("Seeded local demo database successfully.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed local CBC demo database.")
    parser.add_argument("--if-empty", action="store_true", help="skip if users already exist")
    args = parser.parse_args()
    seed(if_empty=args.if_empty)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
