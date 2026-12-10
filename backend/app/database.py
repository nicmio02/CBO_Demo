from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import re
import threading
from typing import Iterable
import uuid

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from backend.app.core.config import Settings, get_settings
from pipeline.orchestration import (
    combine_stored_scores,
    samples_covered_by_merges,
    stored_extraction_rows,
    stored_score_values,
)


def _ensure_executemany() -> None:
    if hasattr(psycopg.Connection, "executemany"):
        return

    def _executemany(self: psycopg.Connection, query: str, params: Iterable[tuple]) -> None:
        with self.cursor() as cur:
            cur.executemany(query, params)

    psycopg.Connection.executemany = _executemany  # type: ignore[attr-defined]


_ensure_executemany()

_INIT_LOCK = threading.Lock()
_INITIALIZED_DATABASES: set[str] = set()
_SCHEMA_INIT_LOCK_ID = 43821761


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(settings: Settings | None = None, *, connect_timeout: int | None = None) -> psycopg.Connection:
    settings = settings or get_settings()
    database_url = settings.database_url.strip().replace("\n", "").replace("\r", "")
    if "sslmode=" not in database_url:
        joiner = "&" if "?" in database_url else "?"
        database_url = f"{database_url}{joiner}sslmode=require"
    # Server-side prepared statements are disabled because a transaction-mode
    # pooler (Supabase, port 6543) shares server connections between clients,
    # so psycopg's auto-prepared "_pg3_N" names collide across connections.
    conn = psycopg.connect(
        database_url, row_factory=dict_row, prepare_threshold=None, connect_timeout=connect_timeout,
    )
    return conn


def _database_key(settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    return settings.database_url.strip().replace("\n", "").replace("\r", "")


def ensure_database_initialized(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    database_key = _database_key(settings)
    if database_key in _INITIALIZED_DATABASES:
        return

    with _INIT_LOCK:
        if database_key in _INITIALIZED_DATABASES:
            return
        init_database(settings=settings)
        _INITIALIZED_DATABASES.add(database_key)


@contextmanager
def get_conn(settings: Settings | None = None):
    ensure_database_initialized(settings)
    conn = _connect(settings)
    try:
        yield conn
    finally:
        conn.close()


def init_database(
    conn: psycopg.Connection | None = None,
    *,
    settings: Settings | None = None,
) -> None:
    owns_conn = conn is None
    conn = conn or _connect(settings)
    statements = [
        """
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            original_name TEXT NOT NULL,
            title TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            status TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_documents_user_created
            ON documents (user_id, created_at DESC)
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_user_hash
            ON documents (user_id, content_hash)
        """,
        """
        ALTER TABLE documents
            ADD COLUMN IF NOT EXISTS project_id TEXT
        """,
        """
        ALTER TABLE documents
            ADD COLUMN IF NOT EXISTS selected_pages JSONB NOT NULL DEFAULT '[]'::jsonb
        """,
        # 'pdf' for a lab report, 'template' for values entered by hand (the
        # Excel template or the entry form); see pipeline/manual_input.py.
        """
        ALTER TABLE documents
            ADD COLUMN IF NOT EXISTS source_type TEXT NOT NULL DEFAULT 'pdf'
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_documents_project
            ON documents (project_id, created_at DESC)
        """,
        """
        CREATE TABLE IF NOT EXISTS document_pages (
            document_id TEXT NOT NULL,
            page_number INTEGER NOT NULL,
            classification TEXT NOT NULL,
            text_preview TEXT NOT NULL,
            width DOUBLE PRECISION,
            height DOUBLE PRECISION,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (document_id, page_number),
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS processing_jobs (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            job_type TEXT NOT NULL,
            status TEXT NOT NULL,
            progress INTEGER NOT NULL DEFAULT 0,
            message TEXT,
            error TEXT,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_jobs_user_created
            ON processing_jobs (user_id, created_at DESC)
        """,
        """
        CREATE TABLE IF NOT EXISTS processing_runs (
            id TEXT PRIMARY KEY,
            job_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            status TEXT NOT NULL,
            parser_route TEXT,
            matcher_route TEXT,
            summary JSONB NOT NULL DEFAULT '{}'::jsonb,
            started_at TIMESTAMPTZ NOT NULL,
            finished_at TIMESTAMPTZ,
            duration_ms INTEGER,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (job_id) REFERENCES processing_jobs(id) ON DELETE CASCADE,
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_processing_runs_document_created
            ON processing_runs (document_id, created_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_processing_runs_status_created
            ON processing_runs (status, created_at DESC)
        """,
        """
        CREATE TABLE IF NOT EXISTS processing_run_events (
            id BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL,
            stage TEXT NOT NULL,
            event_type TEXT NOT NULL,
            label TEXT NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            duration_ms INTEGER,
            created_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (run_id) REFERENCES processing_runs(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_processing_run_events_run_created
            ON processing_run_events (run_id, created_at ASC)
        """,
        """
        CREATE TABLE IF NOT EXISTS samples (
            id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            display_name TEXT NOT NULL,
            project_id TEXT,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (id, user_id)
        )
        """,
        """
        ALTER TABLE samples
            ADD COLUMN IF NOT EXISTS project_id TEXT
        """,
        """
        ALTER TABLE samples
            ADD COLUMN IF NOT EXISTS sample_group_id TEXT
        """,
        """
        ALTER TABLE samples
            ADD COLUMN IF NOT EXISTS merge_status TEXT NOT NULL DEFAULT 'standalone'
        """,
        """
        ALTER TABLE samples
            ADD COLUMN IF NOT EXISTS merge_metadata JSONB
        """,
        """
        ALTER TABLE samples
            ADD COLUMN IF NOT EXISTS display_name_is_custom BOOLEAN NOT NULL DEFAULT FALSE
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_samples_project
            ON samples (user_id, project_id, updated_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_samples_group
            ON samples (user_id, sample_group_id, updated_at DESC)
        """,
        """
        CREATE TABLE IF NOT EXISTS sample_sources (
            sample_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (sample_id, user_id, document_id),
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        # The user's decision about pairing one WBO sample with one supplement
        # sample: 'pair' (merge them whatever the keys say) or 'separate'
        # (never merge them automatically). Sample ids are stored ids.
        """
        CREATE TABLE IF NOT EXISTS sample_pair_choices (
            user_id TEXT NOT NULL,
            wbo_document_id TEXT NOT NULL,
            wbo_sample_id TEXT NOT NULL,
            supplement_document_id TEXT NOT NULL,
            supplement_sample_id TEXT NOT NULL,
            choice TEXT NOT NULL CHECK (choice IN ('pair', 'separate')),
            created_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (user_id, wbo_document_id, wbo_sample_id,
                         supplement_document_id, supplement_sample_id),
            FOREIGN KEY (wbo_document_id) REFERENCES documents(id) ON DELETE CASCADE,
            FOREIGN KEY (supplement_document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS extracted_parameters (
            id BIGSERIAL PRIMARY KEY,
            document_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            sample_id TEXT NOT NULL,
            parameter TEXT NOT NULL,
            value TEXT,
            unit TEXT,
            created_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        """
        ALTER TABLE extracted_parameters
            ADD COLUMN IF NOT EXISTS source_format TEXT
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_extracted_sample
            ON extracted_parameters (user_id, sample_id)
        """,
        """
        CREATE TABLE IF NOT EXISTS scored_parameters (
            user_id TEXT NOT NULL,
            sample_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            parameter TEXT NOT NULL,
            value DOUBLE PRECISION,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (user_id, sample_id, document_id, parameter),
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_scored_sample
            ON scored_parameters (user_id, sample_id)
        """,
        # Monitoring only: how each value was produced (the matcher's diagnostic
        # rows). Nothing scores from it; see replace_value_provenance.
        """
        CREATE TABLE IF NOT EXISTS value_provenance (
            id BIGSERIAL PRIMARY KEY,
            user_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            sample_id TEXT NOT NULL,
            canonical_parameter TEXT,
            extracted_parameter TEXT,
            extracted_value TEXT,
            extracted_unit TEXT,
            converted_value DOUBLE PRECISION,
            converted_unit TEXT,
            status TEXT,
            conversion_source TEXT,
            confidence DOUBLE PRECISION,
            calculation_detail TEXT,
            created_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_value_provenance_sample
            ON value_provenance (user_id, sample_id)
        """,
        # A value a user corrected. The matcher applies it every time the
        # sample is scored, so it survives reprocessing until it is removed.
        """
        CREATE TABLE IF NOT EXISTS user_norm_overrides (
            user_id TEXT NOT NULL,
            target TEXT NOT NULL,
            parameter TEXT NOT NULL,
            min_value DOUBLE PRECISION,
            max_value DOUBLE PRECISION,
            default_min DOUBLE PRECISION,
            default_max DOUBLE PRECISION,
            updated_by TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (user_id, target, parameter)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS value_corrections (
            user_id TEXT NOT NULL,
            sample_id TEXT NOT NULL,
            parameter TEXT NOT NULL,
            value DOUBLE PRECISION NOT NULL,
            original_value DOUBLE PRECISION,
            note TEXT,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (user_id, sample_id, parameter)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS companies (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            contact_name TEXT,
            contact_email TEXT,
            contact_phone TEXT,
            address TEXT,
            notes TEXT,
            logo_url TEXT,
            primary_color TEXT NOT NULL DEFAULT '#236b38',
            secondary_color TEXT NOT NULL DEFAULT '#174d2a',
            accent_color TEXT NOT NULL DEFAULT '#ffb13d',
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS app_users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            company_id TEXT NOT NULL,
            is_admin BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            company_id TEXT,
            owner_user_id TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id) ON DELETE CASCADE
        )
        """,
        # A project made for an upload done "without a project": reports only
        # pair within a project, so every upload has one, but these are not
        # offered in the project pickers.
        """
        ALTER TABLE projects
            ADD COLUMN IF NOT EXISTS is_loose BOOLEAN NOT NULL DEFAULT FALSE
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_projects_company_created
            ON projects (company_id, created_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_projects_owner_created
            ON projects (owner_user_id, created_at DESC)
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_company_name_unique
            ON projects (company_id, lower(name))
            WHERE company_id IS NOT NULL
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_owner_name_unique
            ON projects (owner_user_id, lower(name))
            WHERE company_id IS NULL
        """,
        """
        CREATE TABLE IF NOT EXISTS sample_groups (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            name TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_sample_groups_project_created
            ON sample_groups (project_id, created_at DESC)
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_sample_groups_project_name_unique
            ON sample_groups (project_id, lower(name))
        """,
        """
        CREATE TABLE IF NOT EXISTS admin_upload_alert_reads (
            document_id TEXT PRIMARY KEY,
            read_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
        )
        """,
        # AI checks: Gemini's advice for the admin (services/ai_checks.py).
        # Nothing scores from it, and no value is ever changed from it.
        """
        CREATE TABLE IF NOT EXISTS ai_checks (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            document_id TEXT,
            run_id TEXT,
            reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
            status TEXT NOT NULL,
            model TEXT,
            calls INTEGER NOT NULL DEFAULT 0,
            summary JSONB NOT NULL DEFAULT '{}'::jsonb,
            narrative TEXT,
            error TEXT,
            reviewed_by TEXT,
            reviewed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL,
            finished_at TIMESTAMPTZ,
            FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE SET NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_ai_checks_created
            ON ai_checks (created_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_ai_checks_document
            ON ai_checks (document_id, created_at DESC)
        """,
        # One row per "format + unknown parameter names" seen, so only something
        # new in a format triggers an AI check (pipeline/ai_crosscheck.py).
        """
        CREATE TABLE IF NOT EXISTS ai_layout_fingerprints (
            fingerprint TEXT PRIMARY KEY,
            format TEXT NOT NULL,
            unknown_names JSONB NOT NULL DEFAULT '[]'::jsonb,
            first_document_id TEXT,
            first_seen TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (first_document_id) REFERENCES documents(id) ON DELETE SET NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_activity_log (
            id BIGSERIAL PRIMARY KEY,
            user_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_user_activity_log_user_created
            ON user_activity_log (user_id, created_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_user_activity_log_created
            ON user_activity_log (created_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_app_users_company
            ON app_users (company_id)
        """,
        """
        ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS username TEXT
        """,
        """
        UPDATE app_users
        SET username = email
        WHERE username IS NULL
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_app_users_username
            ON app_users (lower(username))
            WHERE username IS NOT NULL
        """,
        """
        ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'approved'
        """,
        """
        UPDATE app_users
        SET status = 'approved'
        WHERE status IS NULL
        """,
        """
        ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS status_updated_at TIMESTAMPTZ
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_app_users_status
            ON app_users (status)
            WHERE status <> 'approved'
        """,
        # Public sign-up. A personal account is a company of kind 'personal' with
        # one member, so every company-scoped query keeps working for it.
        """
        ALTER TABLE companies
            ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'organisation'
        """,
        """
        ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS org_role TEXT NOT NULL DEFAULT 'member'
        """,
        # A company without an owner gets its earliest active account as owner.
        # Removing an account leaves its role alone, so this only fills real gaps.
        """
        UPDATE app_users u
        SET org_role = 'owner'
        WHERE u.id IN (
                SELECT DISTINCT ON (company_id) id
                FROM app_users
                ORDER BY company_id, (status = 'approved') DESC, created_at ASC, id ASC
            )
            AND NOT EXISTS (
                SELECT 1 FROM app_users o
                WHERE o.company_id = u.company_id AND o.org_role = 'owner'
            )
        """,
        """
        ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS display_name TEXT
        """,
        # Whether the account had to verify its email is fixed when it signs up,
        # so switching verification on later never locks out existing accounts.
        """
        ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS email_verification_required BOOLEAN NOT NULL DEFAULT FALSE
        """,
        """
        ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ
        """,
        # 'rejected' (old approval flow) is now 'removed': blocked, data kept, restorable.
        """
        UPDATE app_users
        SET status = 'removed'
        WHERE status = 'rejected'
        """,
        """
        CREATE TABLE IF NOT EXISTS company_invites (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_by TEXT,
            created_at TIMESTAMPTZ NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            accepted_by TEXT,
            accepted_at TIMESTAMPTZ,
            revoked_at TIMESTAMPTZ,
            FOREIGN KEY (company_id) REFERENCES companies(id) ON DELETE CASCADE,
            FOREIGN KEY (created_by) REFERENCES app_users(id) ON DELETE SET NULL,
            FOREIGN KEY (accepted_by) REFERENCES app_users(id) ON DELETE SET NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_company_invites_company
            ON company_invites (company_id, created_at DESC)
        """,
        """
        CREATE TABLE IF NOT EXISTS email_tokens (
            id BIGSERIAL PRIMARY KEY,
            user_id TEXT NOT NULL,
            purpose TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            used_at TIMESTAMPTZ,
            FOREIGN KEY (user_id) REFERENCES app_users(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_email_tokens_user
            ON email_tokens (user_id, purpose)
        """,
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value JSONB NOT NULL,
            updated_by TEXT,
            updated_at TIMESTAMPTZ NOT NULL
        )
        """,
        # One row per acceptance or refusal, never updated: the record of which
        # version of which text each person agreed to, and when.
        """
        CREATE TABLE IF NOT EXISTS user_agreements (
            id BIGSERIAL PRIMARY KEY,
            user_id TEXT NOT NULL,
            agreement TEXT NOT NULL,
            version TEXT NOT NULL,
            accepted BOOLEAN NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            FOREIGN KEY (user_id) REFERENCES app_users(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_user_agreements_user
            ON user_agreements (user_id, agreement, id DESC)
        """,
        # Sessions issued before this moment stop working (see deps.get_current_user).
        """
        ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ
        """,
    ]
    try:
        # Serialize schema bootstrap across workers/processes without letting
        # service startup hang behind a stale or long-running migration attempt.
        lock_row = conn.execute(
            "SELECT pg_try_advisory_lock(%s) AS locked",
            (_SCHEMA_INIT_LOCK_ID,),
        ).fetchone()
        if not lock_row or not lock_row["locked"]:
            conn.rollback()
            return
        monitoring_statements = [
            statement
            for statement in statements
            if "processing_runs" in statement or "processing_run_events" in statement
        ]
        core_statements = [
            statement for statement in statements if statement not in monitoring_statements
        ]
        for statement in core_statements:
            conn.execute(statement)
        conn.commit()

        for statement in monitoring_statements:
            try:
                conn.execute(statement)
                conn.commit()
            except psycopg.Error:
                conn.rollback()

        # These tables sit in Supabase's public schema, which its REST API serves to
        # anyone holding the anon key shipped in the frontend. RLS with no policies
        # closes that. The backend is unaffected: it connects as the tables' owner,
        # which RLS does not apply to, and only an owner can run this ALTER at all.
        for table in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", "\n".join(statements)):
            try:
                conn.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
                conn.commit()
            except psycopg.Error as exc:
                conn.rollback()
                print(f"Could not enable row level security on {table}: {exc}")
    finally:
        try:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_SCHEMA_INIT_LOCK_ID,))
            conn.commit()
        except psycopg.Error:
            conn.rollback()
        if owns_conn:
            conn.close()


def row_to_dict(row: dict | None) -> dict | None:
    return dict(row) if row is not None else None


def _normalize_selected_pages(value) -> list[int]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, (list, tuple, set)):
        return []
    pages: list[int] = []
    for item in value:
        try:
            page_number = int(item)
        except (TypeError, ValueError):
            continue
        if page_number > 0 and page_number not in pages:
            pages.append(page_number)
    return sorted(pages)


def _document_row(row: dict | None) -> dict | None:
    item = row_to_dict(row)
    if item is not None:
        item["selected_pages"] = _normalize_selected_pages(item.get("selected_pages"))
    return item


def _user_company_id(conn: psycopg.Connection, user_id: str) -> str | None:
    row = conn.execute(
        "SELECT company_id FROM app_users WHERE id = %s",
        (user_id,),
    ).fetchone()
    return str(row["company_id"]) if row and row.get("company_id") else None


def _project_scope_condition(company_id: str | None) -> str:
    return "p.company_id = %s" if company_id else "p.company_id IS NULL AND p.owner_user_id = %s"


def list_projects_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    is_admin: bool = False,
) -> list[dict]:
    if is_admin:
        rows = conn.execute(
            """
            SELECT p.*, c.name AS company_name, COUNT(d.id) AS document_count
            FROM projects p
            LEFT JOIN companies c ON c.id = p.company_id
            LEFT JOIN documents d ON d.project_id = p.id
            GROUP BY p.id, c.name
            ORDER BY p.updated_at DESC, p.created_at DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]

    company_id = _user_company_id(conn, user_id)
    scope_value = company_id or user_id
    rows = conn.execute(
        f"""
        SELECT p.*, c.name AS company_name, COUNT(d.id) AS document_count
        FROM projects p
        LEFT JOIN companies c ON c.id = p.company_id
        LEFT JOIN documents d ON d.project_id = p.id
        WHERE {_project_scope_condition(company_id)}
        GROUP BY p.id, c.name
        ORDER BY p.updated_at DESC, p.created_at DESC
        """,
        (scope_value,),
    ).fetchall()
    return [dict(row) for row in rows]


def create_project(
    conn: psycopg.Connection,
    *,
    user_id: str,
    name: str,
) -> dict:
    project_name = name.strip()
    if not project_name:
        raise ValueError("Project name is required.")

    company_id = _user_company_id(conn, user_id)
    now = utc_now()
    project_id = uuid.uuid4().hex
    row = conn.execute(
        """
        INSERT INTO projects (
            id, name, company_id, owner_user_id, created_by, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
        RETURNING *
        """,
        (project_id, project_name, company_id, user_id, user_id, now, now),
    ).fetchone()
    if not row:
        row = conn.execute(
            f"""
            SELECT p.*
            FROM projects p
            WHERE {_project_scope_condition(company_id)}
                AND lower(p.name) = lower(%s)
            """,
            (company_id or user_id, project_name),
        ).fetchone()
    conn.commit()
    project = get_project(conn, row["id"]) if row else None
    return project or {}


def create_loose_project(conn: psycopg.Connection, *, user_id: str, label: str) -> dict:
    """A project for one upload done without choosing a project.

    `label` names it, e.g. "Losse upload 19-11-2026 14:05"; project names are
    unique per account, so " (2)", " (3)", ... is added when it is taken.
    """
    company_id = _user_company_id(conn, user_id)
    taken = {
        row["name"].lower()
        for row in conn.execute(
            f"SELECT p.name FROM projects p WHERE {_project_scope_condition(company_id)} AND p.name ILIKE %s",
            (company_id or user_id, label + "%"),
        ).fetchall()
    }
    name, number = label, 2
    while name.lower() in taken:
        name, number = f"{label} ({number})", number + 1
    now = utc_now()
    project_id = uuid.uuid4().hex
    conn.execute(
        """
        INSERT INTO projects (
            id, name, company_id, owner_user_id, created_by, created_at, updated_at, is_loose
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE)
        """,
        (project_id, name, company_id, user_id, user_id, now, now),
    )
    conn.commit()
    return get_project(conn, project_id) or {}


def get_project(conn: psycopg.Connection, project_id: str) -> dict | None:
    row = conn.execute(
        """
        SELECT p.*, c.name AS company_name, COUNT(d.id) AS document_count
        FROM projects p
        LEFT JOIN companies c ON c.id = p.company_id
        LEFT JOIN documents d ON d.project_id = p.id
        WHERE p.id = %s
        GROUP BY p.id, c.name
        """,
        (project_id,),
    ).fetchone()
    return row_to_dict(row)


def get_project_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
    is_admin: bool = False,
) -> dict | None:
    if is_admin:
        return get_project(conn, project_id)
    company_id = _user_company_id(conn, user_id)
    scope_value = company_id or user_id
    row = conn.execute(
        f"""
        SELECT p.*, c.name AS company_name, COUNT(d.id) AS document_count
        FROM projects p
        LEFT JOIN companies c ON c.id = p.company_id
        LEFT JOIN documents d ON d.project_id = p.id
        WHERE p.id = %s
            AND {_project_scope_condition(company_id)}
        GROUP BY p.id, c.name
        """,
        (project_id, scope_value),
    ).fetchone()
    return row_to_dict(row)


def list_sample_groups_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    is_admin: bool = False,
) -> list[dict]:
    if is_admin:
        rows = conn.execute(
            """
            SELECT sg.*, p.name AS project_name, COUNT(s.id) AS sample_count
            FROM sample_groups sg
            JOIN projects p ON p.id = sg.project_id
            LEFT JOIN samples s ON s.sample_group_id = sg.id
            GROUP BY sg.id, p.name
            ORDER BY p.name ASC, sg.name ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]

    company_id = _user_company_id(conn, user_id)
    scope_value = company_id or user_id
    rows = conn.execute(
        f"""
        SELECT sg.*, p.name AS project_name, COUNT(s.id) AS sample_count
        FROM sample_groups sg
        JOIN projects p ON p.id = sg.project_id
        LEFT JOIN samples s ON s.sample_group_id = sg.id
        WHERE {_project_scope_condition(company_id)}
        GROUP BY sg.id, p.name
        ORDER BY p.name ASC, sg.name ASC
        """,
        (scope_value,),
    ).fetchall()
    return [dict(row) for row in rows]


def get_sample_group_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_group_id: str,
    project_id: str | None = None,
    is_admin: bool = False,
) -> dict | None:
    params: list[str] = [sample_group_id]
    project_filter = ""
    if project_id:
        project_filter = "AND sg.project_id = %s"
        params.append(project_id)

    if is_admin:
        row = conn.execute(
            f"""
            SELECT sg.*, p.name AS project_name, COUNT(s.id) AS sample_count
            FROM sample_groups sg
            JOIN projects p ON p.id = sg.project_id
            LEFT JOIN samples s ON s.sample_group_id = sg.id
            WHERE sg.id = %s
                {project_filter}
            GROUP BY sg.id, p.name
            """,
            tuple(params),
        ).fetchone()
        return row_to_dict(row)

    company_id = _user_company_id(conn, user_id)
    params.append(company_id or user_id)
    row = conn.execute(
        f"""
        SELECT sg.*, p.name AS project_name, COUNT(s.id) AS sample_count
        FROM sample_groups sg
        JOIN projects p ON p.id = sg.project_id
        LEFT JOIN samples s ON s.sample_group_id = sg.id
        WHERE sg.id = %s
            {project_filter}
            AND {_project_scope_condition(company_id)}
        GROUP BY sg.id, p.name
        """,
        tuple(params),
    ).fetchone()
    return row_to_dict(row)


def create_sample_group(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
    name: str,
) -> dict:
    group_name = name.strip()
    if not group_name:
        raise ValueError("Sample group name is required.")

    now = utc_now()
    group_id = uuid.uuid4().hex
    row = conn.execute(
        """
        INSERT INTO sample_groups (
            id, project_id, name, created_by, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
        RETURNING *
        """,
        (group_id, project_id, group_name, user_id, now, now),
    ).fetchone()
    if not row:
        row = conn.execute(
            """
            SELECT *
            FROM sample_groups
            WHERE project_id = %s
                AND lower(name) = lower(%s)
            """,
            (project_id, group_name),
        ).fetchone()
    conn.commit()
    return get_sample_group_for_user(
        conn,
        user_id=user_id,
        sample_group_id=row["id"],
        project_id=project_id,
    ) or dict(row)


def delete_sample_group_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_group_id: str,
    is_admin: bool = False,
) -> bool:
    group = get_sample_group_for_user(
        conn,
        user_id=user_id,
        sample_group_id=sample_group_id,
        is_admin=is_admin,
    )
    if not group:
        return False

    conn.execute(
        """
        UPDATE samples
        SET sample_group_id = NULL,
            updated_at = %s
        WHERE sample_group_id = %s
        """,
        (utc_now(), sample_group_id),
    )
    result = conn.execute(
        """
        DELETE FROM sample_groups
        WHERE id = %s
        """,
        (sample_group_id,),
    )
    conn.commit()
    return result.rowcount > 0


def delete_sample_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_id: str,
) -> bool:
    result = conn.execute(
        "DELETE FROM samples WHERE id = %s AND user_id = %s RETURNING id",
        (sample_id, user_id),
    )
    deleted = result.fetchone() is not None
    if deleted:
        conn.execute(
            "DELETE FROM value_corrections WHERE user_id = %s AND sample_id = %s",
            (user_id, sample_id),
        )
    conn.commit()
    return deleted


def may_delete_project(project: dict, account: dict | None) -> bool:
    """Whether an account may delete a project it can see: its creator or the organisation's owner.

    Admins are allowed by the caller. Deleting only detaches the project's samples
    and documents, but it does undo everyone's sorting into that project.
    """
    if not account:
        return False
    if project.get("owner_user_id") == account.get("id"):
        return True
    return (
        account.get("org_role") == "owner"
        and project.get("company_id") is not None
        and project.get("company_id") == account.get("company_id")
    )


def delete_project_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
    is_admin: bool = False,
) -> bool:
    project = get_project_for_user(
        conn,
        user_id=user_id,
        project_id=project_id,
        is_admin=is_admin,
    )
    if not project:
        return False

    conn.execute(
        """
        UPDATE samples
        SET project_id = NULL,
            sample_group_id = NULL,
            updated_at = %s
        WHERE project_id = %s
            OR sample_group_id IN (
                SELECT id
                FROM sample_groups
                WHERE project_id = %s
            )
        """,
        (utc_now(), project_id, project_id),
    )
    conn.execute(
        """
        UPDATE documents
        SET project_id = NULL,
            updated_at = %s
        WHERE project_id = %s
        """,
        (utc_now(), project_id),
    )
    result = conn.execute(
        """
        DELETE FROM projects
        WHERE id = %s
        """,
        (project_id,),
    )
    conn.commit()
    return result.rowcount > 0


def update_document_settings(
    conn: psycopg.Connection,
    *,
    document_id: str,
    title_provided: bool = False,
    title: str | None = None,
    project_id_provided: bool = False,
    project_id: str | None = None,
    selected_pages_provided: bool = False,
    selected_pages: list[int] | None = None,
) -> dict | None:
    assignments = ["updated_at = %s"]
    values: list = [utc_now()]
    if title_provided:
        assignments.append("title = %s")
        values.append((title or "").strip())
    if project_id_provided:
        assignments.append("project_id = %s")
        values.append(project_id or None)
    if selected_pages_provided:
        assignments.append("selected_pages = %s::jsonb")
        values.append(json.dumps(_normalize_selected_pages(selected_pages)))
    if len(assignments) == 1:
        return get_document_by_id(conn, document_id)
    values.append(document_id)
    conn.execute(
        f"UPDATE documents SET {', '.join(assignments)} WHERE id = %s",
        tuple(values),
    )
    conn.commit()
    return get_document_by_id(conn, document_id)


def list_document_pages(conn: psycopg.Connection, document_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT document_id, page_number, classification, text_preview, width, height,
            created_at, updated_at
        FROM document_pages
        WHERE document_id = %s
        ORDER BY page_number ASC
        """,
        (document_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def replace_document_pages(
    conn: psycopg.Connection,
    *,
    document_id: str,
    pages: Iterable[dict],
) -> list[dict]:
    now = utc_now()
    conn.execute("DELETE FROM document_pages WHERE document_id = %s", (document_id,))
    for page in pages:
        conn.execute(
            """
            INSERT INTO document_pages (
                document_id, page_number, classification, text_preview,
                width, height, created_at, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                document_id,
                int(page["page_number"]),
                str(page["classification"]),
                str(page.get("text_preview") or ""),
                page.get("width"),
                page.get("height"),
                now,
                now,
            ),
        )
    conn.commit()
    return list_document_pages(conn, document_id)


def create_document(
    conn: psycopg.Connection,
    *,
    document_id: str,
    user_id: str,
    original_name: str,
    title: str,
    stored_path: str,
    content_hash: str,
    file_size: int,
    project_id: str | None = None,
    source_type: str = "pdf",
) -> dict:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO documents (
            id, user_id, original_name, title, stored_path, content_hash,
            file_size, status, project_id, source_type, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            document_id,
            user_id,
            original_name,
            title,
            stored_path,
            content_hash,
            file_size,
            "uploaded",
            project_id,
            source_type,
            now,
            now,
        ),
    )
    conn.commit()
    return get_document(conn, user_id, document_id)


def get_document_by_hash(conn: psycopg.Connection, user_id: str, content_hash: str) -> dict | None:
    row = conn.execute(
        """
        SELECT d.*, p.name AS project_name
        FROM documents d
        LEFT JOIN projects p ON p.id = d.project_id
        WHERE d.user_id = %s AND d.content_hash = %s
        """,
        (user_id, content_hash),
    ).fetchone()
    return _document_row(row)


def get_document(conn: psycopg.Connection, user_id: str, document_id: str) -> dict | None:
    row = conn.execute(
        """
        SELECT d.*, p.name AS project_name
        FROM documents d
        LEFT JOIN projects p ON p.id = d.project_id
        WHERE d.user_id = %s AND d.id = %s
        """,
        (user_id, document_id),
    ).fetchone()
    return _document_row(row)


def get_document_by_id(conn: psycopg.Connection, document_id: str) -> dict | None:
    row = conn.execute(
        """
        SELECT d.*, p.name AS project_name
        FROM documents d
        LEFT JOIN projects p ON p.id = d.project_id
        WHERE d.id = %s
        """,
        (document_id,),
    ).fetchone()
    return _document_row(row)


def list_documents(conn: psycopg.Connection, user_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT d.*, u.username AS owner_username, c.name AS owner_company_name,
            p.name AS project_name
        FROM documents d
        LEFT JOIN app_users u ON u.id = d.user_id
        LEFT JOIN companies c ON c.id = u.company_id
        LEFT JOIN projects p ON p.id = d.project_id
        WHERE d.user_id = %s
        ORDER BY d.created_at DESC
        """,
        (user_id,),
    ).fetchall()
    return [item for item in (_document_row(row) for row in rows) if item is not None]


def list_all_documents(conn: psycopg.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT d.*, u.username AS owner_username, c.name AS owner_company_name,
            p.name AS project_name
        FROM documents d
        LEFT JOIN app_users u ON u.id = d.user_id
        LEFT JOIN companies c ON c.id = u.company_id
        LEFT JOIN projects p ON p.id = d.project_id
        ORDER BY d.created_at DESC
        """,
    ).fetchall()
    return [item for item in (_document_row(row) for row in rows) if item is not None]


def list_admin_upload_alerts(conn: psycopg.Connection, limit: int = 60) -> list[dict]:
    rows = conn.execute(
        """
        WITH latest_jobs AS (
            SELECT DISTINCT ON (document_id)
                id,
                document_id,
                status,
                progress,
                message,
                error,
                created_at
            FROM processing_jobs
            ORDER BY document_id, created_at DESC
        ),
        latest_runs AS (
            SELECT DISTINCT ON (document_id)
                id,
                document_id,
                parser_route,
                matcher_route,
                duration_ms,
                created_at
            FROM processing_runs
            ORDER BY document_id, created_at DESC
        ),
        raw_counts AS (
            SELECT document_id, COUNT(*) AS raw_parameter_count
            FROM extracted_parameters
            GROUP BY document_id
        ),
        scored_counts AS (
            SELECT document_id, COUNT(*) AS scored_parameter_count
            FROM scored_parameters
            GROUP BY document_id
        ),
        sample_counts AS (
            SELECT document_id, COUNT(DISTINCT sample_id) AS sample_count
            FROM sample_sources
            GROUP BY document_id
        )
        SELECT
            d.id AS document_id,
            d.title AS document_title,
            d.original_name,
            d.project_id,
            p.name AS project_name,
            d.file_size,
            d.status AS document_status,
            d.created_at AS uploaded_at,
            d.user_id AS account_id,
            u.username AS account_username,
            u.email AS account_email,
            c.id AS company_id,
            c.name AS company_name,
            c.logo_url AS company_logo_url,
            COALESCE(ar.document_id IS NOT NULL, FALSE) AS is_read,
            j.id AS job_id,
            j.status AS job_status,
            j.progress AS job_progress,
            j.message AS job_message,
            j.error AS job_error,
            r.id AS run_id,
            r.parser_route,
            r.matcher_route,
            r.duration_ms AS run_duration_ms,
            COALESCE(sc.sample_count, 0) AS sample_count,
            COALESCE(rc.raw_parameter_count, 0) AS raw_parameter_count,
            COALESCE(spc.scored_parameter_count, 0) AS scored_parameter_count
        FROM documents d
        LEFT JOIN projects p ON p.id = d.project_id
        LEFT JOIN app_users u ON u.id = d.user_id
        LEFT JOIN companies c ON c.id = u.company_id
        LEFT JOIN admin_upload_alert_reads ar ON ar.document_id = d.id
        LEFT JOIN latest_jobs j ON j.document_id = d.id
        LEFT JOIN latest_runs r ON r.document_id = d.id
        LEFT JOIN raw_counts rc ON rc.document_id = d.id
        LEFT JOIN scored_counts spc ON spc.document_id = d.id
        LEFT JOIN sample_counts sc ON sc.document_id = d.id
        ORDER BY d.created_at DESC
        LIMIT %s
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def mark_admin_upload_alert_read(conn: psycopg.Connection, document_id: str) -> bool:
    if not conn.execute("SELECT 1 FROM documents WHERE id = %s", (document_id,)).fetchone():
        return False
    now = utc_now()
    conn.execute(
        """
        INSERT INTO admin_upload_alert_reads (document_id, read_at)
        VALUES (%s, %s)
        ON CONFLICT (document_id) DO UPDATE SET read_at = excluded.read_at
        """,
        (document_id, now),
    )
    conn.commit()
    return True


def mark_all_admin_upload_alerts_read(conn: psycopg.Connection) -> int:
    now = utc_now()
    rows = conn.execute(
        """
        INSERT INTO admin_upload_alert_reads (document_id, read_at)
        SELECT d.id, %s
        FROM documents d
        WHERE NOT EXISTS (
            SELECT 1 FROM admin_upload_alert_reads ar WHERE ar.document_id = d.id
        )
        RETURNING document_id
        """,
        (now,),
    ).fetchall()
    conn.commit()
    return len(rows)


def log_user_activity(
    conn: psycopg.Connection,
    *,
    user_id: str,
    event_type: str,
    metadata: dict | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO user_activity_log (user_id, event_type, metadata, created_at)
        VALUES (%s, %s, %s::jsonb, %s)
        """,
        (user_id, event_type, json.dumps(metadata or {}), utc_now()),
    )
    conn.commit()


def list_user_activity(
    conn: psycopg.Connection,
    *,
    limit: int = 100,
    event_type: str | None = None,
    user_id: str | None = None,
) -> list[dict]:
    clauses = []
    params: list[object] = []
    if event_type:
        clauses.append("a.event_type = %s")
        params.append(event_type)
    if user_id:
        clauses.append("a.user_id = %s")
        params.append(user_id)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)

    rows = conn.execute(
        f"""
        SELECT
            a.id,
            a.user_id,
            u.username AS account_username,
            u.email AS account_email,
            c.id AS company_id,
            c.name AS company_name,
            a.event_type,
            a.metadata,
            a.created_at
        FROM user_activity_log a
        LEFT JOIN app_users u ON u.id = a.user_id
        LEFT JOIN companies c ON c.id = u.company_id
        {where_sql}
        ORDER BY a.created_at DESC
        LIMIT %s
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def log_user_activity_safely(
    *,
    user_id: str,
    event_type: str,
    metadata: dict | None = None,
) -> None:
    """Log on a connection of its own and never raise.

    Activity logging must not break the action being logged, and must not
    commit or roll back the caller's open transaction either.
    """
    try:
        with get_conn() as conn:
            log_user_activity(conn, user_id=user_id, event_type=event_type, metadata=metadata)
    except Exception:
        pass


def log_reprocess_activity_safely(
    *,
    user_id: str,
    document_id: str,
    metadata: dict | None = None,
) -> None:
    """Log a `reprocess` event when the document already had an earlier job.

    The first processing run follows the upload, which is logged as `upload`.
    Never raises, like log_user_activity_safely.
    """
    try:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM processing_jobs WHERE document_id = %s",
                (document_id,),
            ).fetchone()
            if row and int(row["n"]) > 1:
                log_user_activity(
                    conn,
                    user_id=user_id,
                    event_type="reprocess",
                    metadata={"document_id": document_id, **(metadata or {})},
                )
    except Exception:
        pass


# Engagement counter name -> the user_activity_log event_type it counts.
ENGAGEMENT_EVENT_COUNTS = {
    "uploads": "upload",
    "analyses": "analysis",
    "reprocesses": "reprocess",
    "merges": "merge",
    "corrections": "value_correction",
    "reports": "report",
    "projects": "project_created",
}


def list_account_engagement(conn: psycopg.Connection, *, days: int) -> list[dict]:
    """Per-account activity totals for the last `days` and the `days` before.

    Approved non-admin accounts only, including accounts with no activity at
    all. Events an admin performed on a customer's behalf (they carry
    `acting_admin_id`) are left out, so they don't inflate the customer.
    `active_days` counts distinct Amsterdam calendar days with any event; it is
    a steadier signal than logins, which fire on every page load.
    """
    now = datetime.now(timezone.utc)
    current_start = now - timedelta(days=days)
    previous_start = now - timedelta(days=2 * days)

    period_columns = []
    for period in ("cur", "prev"):
        in_period = f"w.period = '{period}'"
        period_columns.append(
            f"COUNT(DISTINCT (w.created_at AT TIME ZONE 'Europe/Amsterdam')::date) "
            f"FILTER (WHERE {in_period}) AS {period}_active_days"
        )
        period_columns.append(
            "COALESCE(SUM(CASE WHEN w.metadata->>'sample_count' ~ '^[0-9]+$' "
            "THEN (w.metadata->>'sample_count')::int END) "
            f"FILTER (WHERE {in_period} AND w.event_type = 'analysis'), 0) "
            f"AS {period}_samples_analysed"
        )
        for name, event_type in ENGAGEMENT_EVENT_COUNTS.items():
            period_columns.append(
                f"COUNT(*) FILTER (WHERE {in_period} AND w.event_type = '{event_type}') "
                f"AS {period}_{name}"
            )

    rows = conn.execute(
        f"""
        WITH windowed AS (
            SELECT
                a.user_id,
                a.event_type,
                a.metadata,
                a.created_at,
                CASE
                    WHEN a.created_at >= %(current_start)s THEN 'cur'
                    WHEN a.created_at >= %(previous_start)s THEN 'prev'
                END AS period
            FROM user_activity_log a
            WHERE NOT (a.metadata ? 'acting_admin_id')
        )
        SELECT
            u.id AS user_id,
            u.username,
            u.email,
            c.id AS company_id,
            c.name AS company_name,
            MIN(w.created_at) AS first_active_at,
            MAX(w.created_at) AS last_active_at,
            {", ".join(period_columns)}
        FROM app_users u
        LEFT JOIN companies c ON c.id = u.company_id
        LEFT JOIN windowed w ON w.user_id = u.id
        WHERE u.status = 'approved' AND NOT COALESCE(u.is_admin, FALSE)
        GROUP BY u.id, u.username, u.email, c.id, c.name
        ORDER BY MAX(w.created_at) DESC NULLS LAST, u.username
        """,
        {"current_start": current_start, "previous_start": previous_start},
    ).fetchall()

    counters = ("active_days", "samples_analysed", *ENGAGEMENT_EVENT_COUNTS)
    result = []
    for row in rows:
        row = dict(row)
        entry = {
            key: row[key]
            for key in (
                "user_id",
                "username",
                "email",
                "company_id",
                "company_name",
                "first_active_at",
                "last_active_at",
            )
        }
        entry["current"] = {name: int(row[f"cur_{name}"] or 0) for name in counters}
        entry["previous"] = {name: int(row[f"prev_{name}"] or 0) for name in counters}
        result.append(entry)
    return result


def delete_document(conn: psycopg.Connection, document_id: str) -> bool:
    cursor = conn.execute(
        "DELETE FROM documents WHERE id = %s",
        (document_id,),
    )
    conn.commit()
    return cursor.rowcount > 0


def sweep_orphan_samples(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_ids: list[str] | None = None,
) -> int:
    """Delete samples that no longer have any source document.

    Pass `sample_ids` to limit the sweep to samples that a specific operation
    detached. Without it the sweep is user-global, which lets one document's
    reprocess delete a sample belonging to another document whose sources were
    concurrently removed.

    Call this AFTER the new sources have been written, not before. Sweeping
    during clear_document_analysis deleted every sample the document owned, and
    reprocessing then recreated them from scratch, losing display_name,
    project_id, sample_group_id, merge_status and merge_metadata each time.
    """
    params: list = [user_id]
    scope = ""
    if sample_ids is not None:
        if not sample_ids:
            return 0
        scope = "AND s.id = ANY(%s)"
        params.append(list(sample_ids))

    cursor = conn.execute(
        f"""
        DELETE FROM samples s
        WHERE s.user_id = %s
            {scope}
            AND NOT EXISTS (
                SELECT 1
                FROM sample_sources ss
                WHERE ss.user_id = s.user_id
                    AND ss.sample_id = s.id
            )
        """,
        tuple(params),
    )
    conn.commit()
    return cursor.rowcount or 0


def clear_document_analysis(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
) -> list[str]:
    conn.execute(
        "DELETE FROM scored_parameters WHERE user_id = %s AND document_id = %s",
        (user_id, document_id),
    )
    detached = [
        r["sample_id"]
        for r in conn.execute(
            "SELECT sample_id FROM sample_sources WHERE user_id = %s AND document_id = %s",
            (user_id, document_id),
        ).fetchall()
    ]
    conn.execute(
        "DELETE FROM sample_sources WHERE user_id = %s AND document_id = %s",
        (user_id, document_id),
    )
    conn.commit()
    # Deliberately NOT sweeping here. The caller sweeps once the reprocess has
    # written its new sources, so samples that come back keep what the user set
    # on them. Returns the detached sample ids to scope that sweep.
    return detached


def update_document_status(
    conn: psycopg.Connection,
    user_id: str,
    document_id: str,
    status: str,
) -> None:
    conn.execute(
        "UPDATE documents SET status = %s, updated_at = %s WHERE user_id = %s AND id = %s",
        (status, utc_now(), user_id, document_id),
    )
    conn.commit()


def create_job(
    conn: psycopg.Connection,
    *,
    job_id: str,
    document_id: str,
    user_id: str,
    job_type: str = "document_processing",
) -> dict:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO processing_jobs (
            id, document_id, user_id, job_type, status, progress, message,
            created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            job_id,
            document_id,
            user_id,
            job_type,
            "queued",
            0,
            "Job aangemaakt",
            now,
            now,
        ),
    )
    conn.commit()
    return get_job(conn, user_id, job_id)


def get_job(conn: psycopg.Connection, user_id: str, job_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM processing_jobs WHERE user_id = %s AND id = %s",
        (user_id, job_id),
    ).fetchone()
    return row_to_dict(row)


def get_latest_job_for_document(
    conn: psycopg.Connection,
    user_id: str,
    document_id: str,
) -> dict | None:
    row = conn.execute(
        """
        SELECT * FROM processing_jobs
        WHERE user_id = %s AND document_id = %s
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (user_id, document_id),
    ).fetchone()
    return row_to_dict(row)


def update_job(
    conn: psycopg.Connection,
    *,
    user_id: str,
    job_id: str,
    status: str | None = None,
    progress: int | None = None,
    message: str | None = None,
    error: str | None = None,
    started: bool = False,
    finished: bool = False,
) -> None:
    current = get_job(conn, user_id, job_id)
    if not current:
        return

    now = utc_now()
    values = {
        "status": status if status is not None else current["status"],
        "progress": progress if progress is not None else current["progress"],
        "message": message if message is not None else current["message"],
        "error": error,
        "updated_at": now,
        "started_at": now if started and not current["started_at"] else current["started_at"],
        "finished_at": now if finished else current["finished_at"],
    }
    conn.execute(
        """
        UPDATE processing_jobs
        SET status = %s, progress = %s, message = %s, error = %s,
            updated_at = %s, started_at = %s, finished_at = %s
        WHERE user_id = %s AND id = %s
        """,
        (
            values["status"],
            values["progress"],
            values["message"],
            values["error"],
            values["updated_at"],
            values["started_at"],
            values["finished_at"],
            user_id,
            job_id,
        ),
    )
    conn.commit()


def mark_stale_processing_jobs(
    conn: psycopg.Connection,
    *,
    max_age_minutes: int = 60,
    statuses: tuple[str, ...] = ("queued", "running"),
    message: str = "Verwerking verlopen",
    error: str = "Processing worker did not report progress before the stale-job timeout.",
) -> int:
    """Fail jobs in `statuses` that have not reported progress for
    `max_age_minutes` (0: all of them). Returns how many."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)).isoformat()
    now = utc_now()
    stale_jobs = conn.execute(
        """
        SELECT id, document_id, user_id
        FROM processing_jobs
        WHERE status = ANY(%s)
            AND updated_at <= %s
        """,
        (list(statuses), cutoff),
    ).fetchall()
    if not stale_jobs:
        return 0

    stale_job_ids = [job["id"] for job in stale_jobs]
    conn.execute(
        """
        UPDATE processing_jobs
        SET status = 'failed',
            progress = 100,
            message = %s,
            error = %s,
            finished_at = COALESCE(finished_at, %s),
            updated_at = %s
        WHERE id = ANY(%s)
        """,
        (message, error, now, now, stale_job_ids),
    )
    conn.execute(
        """
        UPDATE processing_runs
        SET status = 'failed',
            summary = summary || %s::jsonb,
            finished_at = COALESCE(finished_at, %s),
            duration_ms = COALESCE(
                duration_ms,
                GREATEST(0, CAST(EXTRACT(EPOCH FROM (%s::timestamptz - started_at)) * 1000 AS INTEGER))
            ),
            updated_at = %s
        WHERE job_id = ANY(%s)
            AND status IN ('queued', 'running')
        """,
        (
            json.dumps({"error": "Processing worker timed out without finishing."}),
            now,
            now,
            now,
            stale_job_ids,
        ),
    )
    for job in stale_jobs:
        latest = get_latest_job_for_document(conn, job["user_id"], job["document_id"])
        if latest and latest["id"] == job["id"]:
            conn.execute(
                "UPDATE documents SET status = 'failed', updated_at = %s WHERE id = %s",
                (now, job["document_id"]),
            )
    conn.commit()
    return len(stale_jobs)


def list_queued_jobs(conn: psycopg.Connection) -> list[dict]:
    """Jobs waiting for a worker, oldest first."""
    rows = conn.execute(
        "SELECT id, document_id, user_id FROM processing_jobs WHERE status = 'queued' ORDER BY created_at, id",
    ).fetchall()
    return [dict(row) for row in rows]


def list_jobs(conn: psycopg.Connection, user_id: str, job_ids: list[str]) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM processing_jobs WHERE user_id = %s AND id = ANY(%s::text[])",
        (user_id, list(job_ids)),
    ).fetchall()
    return [row_to_dict(row) for row in rows]


def start_run(
    conn: psycopg.Connection,
    *,
    job_id: str,
    document_id: str,
    user_id: str,
) -> dict:
    now = utc_now()
    run_id = uuid.uuid4().hex
    conn.execute(
        """
        INSERT INTO processing_runs (
            id, job_id, document_id, user_id, status, summary,
            started_at, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
        """,
        (run_id, job_id, document_id, user_id, "running", "{}", now, now, now),
    )
    conn.commit()
    return get_processing_run(conn, run_id) or {}


def record_event(
    conn: psycopg.Connection,
    *,
    run_id: str,
    stage: str,
    event_type: str,
    label: str,
    metadata: dict | None = None,
    started_at: str | None = None,
    finished_at: str | None = None,
    duration_ms: int | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO processing_run_events (
            run_id, stage, event_type, label, metadata,
            started_at, finished_at, duration_ms, created_at
        )
        VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s)
        """,
        (
            run_id,
            stage,
            event_type,
            label,
            json.dumps(metadata or {}),
            started_at,
            finished_at,
            duration_ms,
            utc_now(),
        ),
    )
    conn.commit()


def finish_run(
    conn: psycopg.Connection,
    *,
    run_id: str,
    status: str,
    summary: dict | None = None,
    parser_route: str | None = None,
    matcher_route: str | None = None,
) -> None:
    current = get_processing_run(conn, run_id)
    if not current:
        return
    finished_at = utc_now()
    started_at = current.get("started_at")
    duration_ms = None
    if started_at:
        started_dt = started_at if isinstance(started_at, datetime) else datetime.fromisoformat(str(started_at))
        finished_dt = datetime.fromisoformat(finished_at)
        duration_ms = max(0, int((finished_dt - started_dt).total_seconds() * 1000))
    conn.execute(
        """
        UPDATE processing_runs
        SET status = %s,
            parser_route = COALESCE(%s, parser_route),
            matcher_route = COALESCE(%s, matcher_route),
            summary = %s::jsonb,
            finished_at = %s,
            duration_ms = %s,
            updated_at = %s
        WHERE id = %s
        """,
        (
            status,
            parser_route,
            matcher_route,
            json.dumps(summary or {}),
            finished_at,
            duration_ms,
            finished_at,
            run_id,
        ),
    )
    conn.commit()


def update_run_summary(
    conn: psycopg.Connection,
    *,
    run_id: str,
    summary: dict,
    parser_route: str | None = None,
    matcher_route: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE processing_runs
        SET summary = %s::jsonb,
            parser_route = COALESCE(%s, parser_route),
            matcher_route = COALESCE(%s, matcher_route),
            updated_at = %s
        WHERE id = %s
        """,
        (json.dumps(summary), parser_route, matcher_route, utc_now(), run_id),
    )
    conn.commit()


def get_processing_run(conn: psycopg.Connection, run_id: str) -> dict | None:
    row = conn.execute(
        """
        SELECT r.*, d.title AS document_title, d.original_name, d.file_size,
            u.username AS owner_username, c.name AS owner_company_name,
            j.status AS job_status, j.progress AS job_progress, j.message AS job_message,
            j.error AS job_error
        FROM processing_runs r
        JOIN documents d ON d.id = r.document_id
        LEFT JOIN processing_jobs j ON j.id = r.job_id
        LEFT JOIN app_users u ON u.id = r.user_id
        LEFT JOIN companies c ON c.id = u.company_id
        WHERE r.id = %s
        """,
        (run_id,),
    ).fetchone()
    return row_to_dict(row)


def list_processing_runs(conn: psycopg.Connection, limit: int = 80) -> list[dict]:
    rows = conn.execute(
        """
        SELECT r.*, d.title AS document_title, d.original_name, d.file_size,
            u.username AS owner_username, c.name AS owner_company_name,
            j.status AS job_status, j.progress AS job_progress, j.message AS job_message,
            j.error AS job_error
        FROM processing_runs r
        JOIN documents d ON d.id = r.document_id
        LEFT JOIN processing_jobs j ON j.id = r.job_id
        LEFT JOIN app_users u ON u.id = r.user_id
        LEFT JOIN companies c ON c.id = u.company_id
        ORDER BY r.created_at DESC
        LIMIT %s
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_processing_runs_for_document(
    conn: psycopg.Connection,
    document_id: str,
    limit: int = 40,
) -> list[dict]:
    rows = conn.execute(
        """
        SELECT r.*, d.title AS document_title, d.original_name, d.file_size,
            u.username AS owner_username, c.name AS owner_company_name,
            j.status AS job_status, j.progress AS job_progress, j.message AS job_message,
            j.error AS job_error
        FROM processing_runs r
        JOIN documents d ON d.id = r.document_id
        LEFT JOIN processing_jobs j ON j.id = r.job_id
        LEFT JOIN app_users u ON u.id = r.user_id
        LEFT JOIN companies c ON c.id = u.company_id
        WHERE r.document_id = %s
        ORDER BY r.created_at DESC
        LIMIT %s
        """,
        (document_id, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def list_processing_run_events(conn: psycopg.Connection, run_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, run_id, stage, event_type, label, metadata,
            started_at, finished_at, duration_ms, created_at
        FROM processing_run_events
        WHERE run_id = %s
        ORDER BY created_at ASC, id ASC
        """,
        (run_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def replace_extracted_parameters(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
    rows: Iterable[dict],
) -> None:
    now = utc_now()
    conn.execute(
        "DELETE FROM extracted_parameters WHERE user_id = %s AND document_id = %s",
        (user_id, document_id),
    )
    insert_rows = [
        (
            document_id,
            user_id,
            row["sample_id"],
            row["parameter"],
            row["value"],
            row["unit"],
            row["source_format"],
            now,
        )
        for row in stored_extraction_rows(rows)
    ]
    chunk_size = 500
    for start in range(0, len(insert_rows), chunk_size):
        chunk = insert_rows[start : start + chunk_size]
        placeholders = ", ".join("(%s, %s, %s, %s, %s, %s, %s, %s)" for _ in chunk)
        flat_params = [value for row in chunk for value in row]
        conn.execute(
            f"""
            INSERT INTO extracted_parameters (
                document_id, user_id, sample_id, parameter, value, unit, source_format, created_at
            )
            VALUES {placeholders}
            """,
            flat_params,
        )
    conn.commit()


def upsert_sample_scores(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
    sample_id: str,
    display_name: str,
    scoring_df: pd.DataFrame,
) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO samples (id, user_id, display_name, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT(id, user_id) DO UPDATE SET
            display_name = CASE
                WHEN samples.display_name_is_custom THEN samples.display_name
                ELSE excluded.display_name
            END,
            updated_at = excluded.updated_at
        """,
        (sample_id, user_id, display_name, now, now),
    )
    conn.execute(
        """
        INSERT INTO sample_sources (sample_id, user_id, document_id, created_at)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (sample_id, user_id, document_id) DO NOTHING
        """,
        (sample_id, user_id, document_id, now),
    )

    if scoring_df.empty:
        conn.commit()
        return

    score_rows = [
        (user_id, sample_id, document_id, parameter, db_value, now, now)
        for parameter, db_value in stored_score_values(scoring_df).items()
    ]

    chunk_size = 500
    for start in range(0, len(score_rows), chunk_size):
        chunk = score_rows[start : start + chunk_size]
        placeholders = ", ".join("(%s, %s, %s, %s, %s, %s, %s)" for _ in chunk)
        flat_params = [value for row_values in chunk for value in row_values]
        conn.execute(
            f"""
            INSERT INTO scored_parameters (
                user_id, sample_id, document_id, parameter, value, created_at, updated_at
            )
            VALUES {placeholders}
            ON CONFLICT(user_id, sample_id, document_id, parameter) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            flat_params,
        )
    conn.commit()


def replace_value_provenance(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
    sample_id: str,
    diagnostic_df: pd.DataFrame | None,
) -> None:
    """Store how a sample's values were produced: the matcher's diagnostic rows
    (the lab's row, the conversion, the calculation), replacing the previous set
    for this sample and document. Call after upsert_sample_scores.

    Monitoring only: nothing scores from this table. A failure is printed and
    rolled back on its own, so it never undoes or blocks the scores the caller
    has already committed."""
    if diagnostic_df is None:
        return

    def text(value):
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return None
        return str(value)

    def number(value):
        try:
            result = float(value)
        except (TypeError, ValueError):
            return None
        return None if pd.isna(result) else result

    try:
        now = utc_now()
        rows = [
            (
                user_id, document_id, sample_id,
                text(row.get("canonical_parameter")),
                text(row.get("extracted_parameter")),
                text(row.get("extracted_value")),
                text(row.get("extracted_unit")),
                number(row.get("converted_value")),
                text(row.get("converted_unit")),
                text(row.get("status")),
                text(row.get("conversion_source")),
                number(row.get("confidence")),
                text(row.get("calculation_detail")) or None,
                now,
            )
            for row in diagnostic_df.to_dict("records")
        ]
        with conn.transaction():
            conn.execute(
                "DELETE FROM value_provenance WHERE user_id = %s AND document_id = %s AND sample_id = %s",
                (user_id, document_id, sample_id),
            )
            if rows:
                with conn.cursor() as cursor:
                    cursor.executemany(
                        """
                        INSERT INTO value_provenance (
                            user_id, document_id, sample_id, canonical_parameter,
                            extracted_parameter, extracted_value, extracted_unit,
                            converted_value, converted_unit, status, conversion_source,
                            confidence, calculation_detail, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        rows,
                    )
    except Exception as exc:
        print(f"Could not store value provenance for sample {sample_id} (document {document_id}): {exc}")


def _json_list(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _normalize_sample_project_data(item: dict) -> dict:
    raw_titles = item.get("document_titles")
    item["document_titles"] = [title for title in _json_list(raw_titles) if title]

    direct_project_id = item.pop("direct_project_id", None)
    direct_project_name = item.pop("direct_project_name", None)
    direct_sample_group_id = item.pop("direct_sample_group_id", None)
    direct_sample_group_name = item.pop("direct_sample_group_name", None)
    projects = []
    seen_project_ids = set()
    if direct_project_id:
        seen_project_ids.add(direct_project_id)
        projects.append(
            {
                "id": direct_project_id,
                "name": direct_project_name or "",
            }
        )
    else:
        for project in _json_list(item.get("projects")):
            if not isinstance(project, dict):
                continue
            project_id = project.get("id")
            if not project_id or project_id in seen_project_ids:
                continue
            seen_project_ids.add(project_id)
            projects.append(
                {
                    "id": project_id,
                    "name": project.get("name") or "",
                }
            )
    projects.sort(key=lambda project: ((project.get("name") or "").lower(), project.get("id") or ""))
    item["projects"] = projects
    item["project_id"] = projects[0]["id"] if len(projects) == 1 else None
    item["project_name"] = projects[0]["name"] if len(projects) == 1 else None
    item["sample_group_id"] = direct_sample_group_id
    item["sample_group_name"] = direct_sample_group_name
    return item


def update_samples_project(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_ids: list[str],
    project_id: str | None,
    sample_group_id: str | None = None,
) -> int:
    normalized_ids = []
    seen_ids = set()
    for sample_id in sample_ids:
        value = str(sample_id or "").strip()
        if not value or value in seen_ids:
            continue
        seen_ids.add(value)
        normalized_ids.append(value)

    if not normalized_ids:
        return 0

    cursor = conn.execute(
        """
        UPDATE samples
        SET project_id = %s,
            sample_group_id = %s,
            updated_at = %s
        WHERE user_id = %s
            AND id = ANY(%s)
        """,
        (project_id or None, sample_group_id or None, utc_now(), user_id, normalized_ids),
    )
    conn.commit()
    return cursor.rowcount or 0


def update_sample_display_name(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_id: str,
    display_name: str,
) -> dict | None:
    sample_id = str(sample_id or "").strip()
    display_name = str(display_name or "").strip()
    if not sample_id or not display_name:
        return None

    cursor = conn.execute(
        """
        UPDATE samples
        SET display_name = %s,
            display_name_is_custom = TRUE,
            updated_at = %s
        WHERE user_id = %s
            AND id = %s
        """,
        (display_name, utc_now(), user_id, sample_id),
    )
    if not cursor.rowcount:
        conn.commit()
        return None

    conn.commit()
    for sample in list_samples(conn, user_id):
        if sample["id"] == sample_id:
            return sample
    return None


def list_samples(conn: psycopg.Connection, user_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            s.id,
            s.display_name,
            s.merge_status,
            s.project_id AS direct_project_id,
            sp.name AS direct_project_name,
            s.sample_group_id AS direct_sample_group_id,
            sg.name AS direct_sample_group_name,
            s.created_at,
            s.updated_at,
            COUNT(DISTINCT ss.document_id) AS document_count,
            COALESCE(json_agg(DISTINCT d.title), '[]') AS document_titles,
            COALESCE(
                jsonb_agg(DISTINCT jsonb_build_object('id', p.id, 'name', p.name))
                    FILTER (WHERE p.id IS NOT NULL),
                '[]'::jsonb
            ) AS projects
        FROM samples s
        LEFT JOIN sample_sources ss
            ON ss.sample_id = s.id AND ss.user_id = s.user_id
        LEFT JOIN documents d
            ON d.id = ss.document_id AND d.user_id = s.user_id
        LEFT JOIN projects sp
            ON sp.id = s.project_id
        LEFT JOIN sample_groups sg
            ON sg.id = s.sample_group_id
        LEFT JOIN projects p
            ON p.id = d.project_id
        WHERE s.user_id = %s
        GROUP BY s.id, s.display_name, s.merge_status, s.project_id, sp.name, s.sample_group_id, sg.name, s.created_at, s.updated_at
        ORDER BY s.updated_at DESC
        """,
        (user_id,),
    ).fetchall()

    samples = []
    for row in rows:
        samples.append(_normalize_sample_project_data(dict(row)))
    return samples


def samples_hidden_by_merges(conn: psycopg.Connection, user_id: str) -> set[str]:
    """Sample ids the analysis page leaves out: document-level samples that
    approved merges replace (pipeline.orchestration.samples_covered_by_merges)."""
    sources: dict[str, set[str]] = {}
    for row in conn.execute(
        """
        SELECT ss.sample_id, ss.document_id
        FROM sample_sources ss
        JOIN samples s ON s.id = ss.sample_id AND s.user_id = ss.user_id
        WHERE ss.user_id = %s AND s.merge_status <> 'approved'
        """,
        (user_id,),
    ).fetchall():
        sources.setdefault(row["sample_id"], set()).add(row["document_id"])
    merges = [
        row["merge_metadata"] or {}
        for row in conn.execute(
            "SELECT merge_metadata FROM samples WHERE user_id = %s AND merge_status = 'approved'",
            (user_id,),
        ).fetchall()
    ]
    return samples_covered_by_merges(sources, merges)


def list_document_samples(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            s.id,
            s.display_name,
            s.project_id AS direct_project_id,
            sp.name AS direct_project_name,
            s.sample_group_id AS direct_sample_group_id,
            sg.name AS direct_sample_group_name,
            s.created_at,
            s.updated_at,
            COUNT(DISTINCT ss_all.document_id) AS document_count,
            COALESCE(json_agg(DISTINCT d_all.title), '[]') AS document_titles,
            COALESCE(
                jsonb_agg(DISTINCT jsonb_build_object('id', p_all.id, 'name', p_all.name))
                    FILTER (WHERE p_all.id IS NOT NULL),
                '[]'::jsonb
            ) AS projects
        FROM sample_sources ss
        JOIN samples s
            ON s.id = ss.sample_id AND s.user_id = ss.user_id
        LEFT JOIN sample_sources ss_all
            ON ss_all.sample_id = s.id AND ss_all.user_id = s.user_id
        LEFT JOIN documents d_all
            ON d_all.id = ss_all.document_id AND d_all.user_id = s.user_id
        LEFT JOIN projects sp
            ON sp.id = s.project_id
        LEFT JOIN sample_groups sg
            ON sg.id = s.sample_group_id
        LEFT JOIN projects p_all
            ON p_all.id = d_all.project_id
        WHERE ss.user_id = %s
            AND ss.document_id = %s
        GROUP BY s.id, s.display_name, s.project_id, sp.name, s.sample_group_id, sg.name, s.created_at, s.updated_at
        ORDER BY s.updated_at DESC
        """,
        (user_id, document_id),
    ).fetchall()

    samples = []
    for row in rows:
        samples.append(_normalize_sample_project_data(dict(row)))
    return samples


def load_sample_corrections(
    conn: psycopg.Connection,
    user_id: str,
    sample_ids: list[str],
) -> dict[str, dict[str, float]]:
    """Corrected values per sample: {sample_id: {parameter: value}}, for
    match_parameters(corrections=...)."""
    corrections: dict[str, dict[str, float]] = {}
    if not sample_ids:
        return corrections
    for row in conn.execute(
        """
        SELECT sample_id, parameter, value FROM value_corrections
        WHERE user_id = %s AND sample_id = ANY(%s::text[])
        """,
        (user_id, list(sample_ids)),
    ).fetchall():
        corrections.setdefault(row["sample_id"], {})[row["parameter"]] = row["value"]
    return corrections


def list_sample_corrections(
    conn: psycopg.Connection,
    user_id: str,
    sample_ids: list[str],
) -> list[dict]:
    """The full correction records for these samples, oldest first."""
    if not sample_ids:
        return []
    return conn.execute(
        """
        SELECT sample_id, parameter, value, original_value, note, created_by,
               created_at, updated_at
        FROM value_corrections
        WHERE user_id = %s AND sample_id = ANY(%s::text[])
        ORDER BY created_at, parameter
        """,
        (user_id, list(sample_ids)),
    ).fetchall()


def upsert_sample_correction(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_id: str,
    parameter: str,
    value: float,
    original_value: float | None,
    note: str | None,
    created_by: str,
) -> None:
    """Set a corrected value. A repeat correction keeps the first record's
    original value, so it always names what the report produced."""
    now = utc_now()
    conn.execute(
        """
        INSERT INTO value_corrections (
            user_id, sample_id, parameter, value, original_value, note,
            created_by, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, sample_id, parameter) DO UPDATE SET
            value = excluded.value,
            note = excluded.note,
            created_by = excluded.created_by,
            updated_at = excluded.updated_at
        """,
        (user_id, sample_id, parameter, value, original_value, note, created_by, now, now),
    )
    conn.commit()


def list_norm_overrides(conn: psycopg.Connection, user_id: str) -> list[dict]:
    """A user's saved norm changes. default_min/default_max are the stored
    norm's limits when the change was saved (None: no limit)."""
    return [
        dict(row)
        for row in conn.execute(
            """
            SELECT target, parameter, min_value, max_value, default_min, default_max, updated_by, updated_at
            FROM user_norm_overrides WHERE user_id = %s ORDER BY target, parameter
            """,
            (user_id,),
        ).fetchall()
    ]


def replace_norm_overrides(
    conn: psycopg.Connection,
    *,
    user_id: str,
    rows: list[dict],
    updated_by: str,
) -> None:
    """Replace all of a user's saved norm changes in one transaction; an empty
    list is the reset to the default norms."""
    now = utc_now()
    conn.execute("DELETE FROM user_norm_overrides WHERE user_id = %s", (user_id,))
    for row in rows:
        conn.execute(
            """
            INSERT INTO user_norm_overrides (
                user_id, target, parameter, min_value, max_value, default_min, default_max, updated_by, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (user_id, row["target"], row["parameter"], row["min"], row["max"],
             row["default_min"], row["default_max"], updated_by, now),
        )
    conn.commit()


def delete_sample_correction(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_id: str,
    parameter: str,
) -> bool:
    result = conn.execute(
        """
        DELETE FROM value_corrections
        WHERE user_id = %s AND sample_id = %s AND parameter = %s
        RETURNING parameter
        """,
        (user_id, sample_id, parameter),
    )
    conn.commit()
    return result.fetchone() is not None


def load_sample_scores(
    conn: psycopg.Connection,
    user_id: str,
    sample_id: str,
) -> dict[str, float | None]:
    rows = conn.execute(
        """
        SELECT parameter, value
        FROM scored_parameters
        WHERE user_id = %s AND sample_id = %s
        ORDER BY updated_at ASC
        """,
        (user_id, sample_id),
    ).fetchall()
    return combine_stored_scores(rows)


def create_company_account(
    conn: psycopg.Connection,
    *,
    company_id: str,
    account_id: str,
    company_name: str,
    contact_name: str | None,
    contact_email: str | None,
    contact_phone: str | None,
    address: str | None,
    notes: str | None,
    logo_url: str | None,
    primary_color: str,
    secondary_color: str,
    accent_color: str,
    account_username: str,
    account_email: str,
    password_hash: str,
    status: str = "approved",
    kind: str = "organisation",
    display_name: str | None = None,
    email_verification_required: bool = False,
    commit: bool = True,
) -> dict:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO companies (
            id, name, contact_name, contact_email, contact_phone, address, notes,
            logo_url, primary_color, secondary_color, accent_color, kind, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            company_id,
            company_name,
            contact_name,
            contact_email,
            contact_phone,
            address,
            notes,
            logo_url,
            primary_color,
            secondary_color,
            accent_color,
            kind,
            now,
            now,
        ),
    )
    # The company's first account owns it.
    conn.execute(
        """
        INSERT INTO app_users (
            id, username, email, password_hash, company_id, is_admin, status, org_role,
            display_name, email_verification_required, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, FALSE, %s, 'owner', %s, %s, %s, %s)
        """,
        (
            account_id,
            account_username.lower(),
            account_email.lower(),
            password_hash,
            company_id,
            status,
            display_name,
            email_verification_required,
            now,
            now,
        ),
    )
    if commit:
        conn.commit()
    return get_company(conn, company_id) or {}


def create_company_user(
    conn: psycopg.Connection,
    *,
    account_id: str,
    company_id: str,
    username: str,
    email: str,
    password_hash: str,
    is_admin: bool = False,
    status: str = "approved",
    display_name: str | None = None,
    org_role: str = "member",
    email_verification_required: bool = False,
    commit: bool = True,
) -> dict:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO app_users (
            id, username, email, password_hash, company_id, is_admin, status, org_role,
            display_name, email_verification_required, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            account_id,
            username.lower(),
            email.lower(),
            password_hash,
            company_id,
            is_admin,
            status,
            org_role,
            display_name,
            email_verification_required,
            now,
            now,
        ),
    )
    if commit:
        conn.commit()
    return get_app_user(conn, account_id) or {}


def get_company(conn: psycopg.Connection, company_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM companies WHERE id = %s",
        (company_id,),
    ).fetchone()
    return row_to_dict(row)


def update_company(
    conn: psycopg.Connection,
    *,
    company_id: str,
    company_name: str,
    contact_name: str | None,
    contact_email: str | None,
    contact_phone: str | None,
    address: str | None,
    notes: str | None,
    logo_url: str | None,
    primary_color: str,
    secondary_color: str,
    accent_color: str,
) -> dict | None:
    conn.execute(
        """
        UPDATE companies
        SET name = %s,
            contact_name = %s,
            contact_email = %s,
            contact_phone = %s,
            address = %s,
            notes = %s,
            logo_url = %s,
            primary_color = %s,
            secondary_color = %s,
            accent_color = %s,
            updated_at = %s
        WHERE id = %s
        """,
        (
            company_name,
            contact_name,
            contact_email,
            contact_phone,
            address,
            notes,
            logo_url,
            primary_color,
            secondary_color,
            accent_color,
            utc_now(),
            company_id,
        ),
    )
    conn.commit()
    return get_company(conn, company_id)


def delete_company(conn: psycopg.Connection, company_id: str) -> dict | None:
    company = get_company(conn, company_id)
    if not company:
        return None

    users = conn.execute(
        "SELECT id, is_admin FROM app_users WHERE company_id = %s",
        (company_id,),
    ).fetchall()
    if any(row.get("is_admin") for row in users):
        raise ValueError("Adminbedrijven kunnen niet worden verwijderd.")

    user_ids = [row["id"] for row in users]
    stored_paths = []
    if user_ids:
        stored_paths = [
            row["stored_path"]
            for row in conn.execute(
                "SELECT stored_path FROM documents WHERE user_id = ANY(%s)",
                (user_ids,),
            ).fetchall()
            if row.get("stored_path")
        ]
        conn.execute(
            "DELETE FROM documents WHERE user_id = ANY(%s)",
            (user_ids,),
        )
        conn.execute(
            "DELETE FROM samples WHERE user_id = ANY(%s)",
            (user_ids,),
        )

    cursor = conn.execute(
        "DELETE FROM companies WHERE id = %s",
        (company_id,),
    )
    conn.commit()
    if cursor.rowcount <= 0:
        return None
    return {
        "company": company,
        "stored_paths": stored_paths,
    }


def get_app_user_by_login(conn: psycopg.Connection, login: str) -> dict | None:
    row = conn.execute(
        """
        SELECT u.*, c.name AS company_name
        FROM app_users u
        LEFT JOIN companies c ON c.id = u.company_id
        WHERE lower(COALESCE(u.username, '')) = lower(%s)
            OR lower(u.email) = lower(%s)
        """,
        (login, login),
    ).fetchone()
    return row_to_dict(row)


def get_app_user(conn: psycopg.Connection, user_id: str) -> dict | None:
    row = conn.execute(
        """
        SELECT u.*, c.name AS company_name
        FROM app_users u
        LEFT JOIN companies c ON c.id = u.company_id
        WHERE u.id = %s
        """,
        (user_id,),
    ).fetchone()
    return row_to_dict(row)


def list_companies(conn: psycopg.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            c.*,
            COUNT(DISTINCT u.id) AS account_count,
            COUNT(DISTINCT d.id) AS document_count
        FROM companies c
        LEFT JOIN app_users u ON u.company_id = c.id
        LEFT JOIN documents d ON d.user_id = u.id
        GROUP BY c.id
        ORDER BY c.created_at DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def list_app_users(conn: psycopg.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT u.id, u.username, u.email, u.company_id, c.name AS company_name, u.is_admin,
            u.status, u.created_at, u.updated_at, u.display_name, u.org_role,
            c.kind AS company_kind, u.email_verification_required, u.email_verified_at,
            u.status_updated_at,
            (
                SELECT a.accepted FROM user_agreements a
                WHERE a.user_id = u.id AND a.agreement = 'contact'
                ORDER BY a.id DESC LIMIT 1
            ) AS contact_consent
        FROM app_users u
        LEFT JOIN companies c ON c.id = u.company_id
        ORDER BY u.created_at DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def list_pending_app_users(conn: psycopg.Connection) -> list[dict]:
    """Accounts waiting for approval, with what the admin needs to decide.

    `invited_by` is set when the account joined through an invite link;
    otherwise it created its organisation at sign-up and is its only member.
    """
    rows = conn.execute(
        """
        SELECT u.id, u.username, u.email, u.display_name, u.company_id, c.name AS company_name,
            c.kind AS company_kind, c.logo_url AS company_logo_url, u.status, u.created_at,
            u.status_updated_at,
            (SELECT COUNT(*) FROM app_users m WHERE m.company_id = u.company_id) AS company_member_count,
            (
                SELECT COALESCE(iu.display_name, iu.email)
                FROM company_invites i
                JOIN app_users iu ON iu.id = i.created_by
                WHERE i.accepted_by = u.id
                LIMIT 1
            ) AS invited_by
        FROM app_users u
        LEFT JOIN companies c ON c.id = u.company_id
        WHERE u.status = 'pending'
        ORDER BY u.created_at ASC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def list_organisations(conn: psycopg.Connection) -> list[dict]:
    """Organisations with at least one approved member; one created by a sign-up
    that is still pending is not an organisation to join yet."""
    rows = conn.execute(
        """
        SELECT c.id, c.name FROM companies c
        WHERE c.kind = 'organisation'
            AND EXISTS (SELECT 1 FROM app_users u WHERE u.company_id = c.id AND u.status = 'approved')
        ORDER BY lower(c.name)
        """
    ).fetchall()
    return [dict(row) for row in rows]


def list_admin_emails(conn: psycopg.Connection, admin_ids: list[str]) -> list[str]:
    """Addresses of the active admins: is_admin rows plus CBC_ADMIN_USER_IDS
    entries, which may be user ids or email addresses."""
    ids = [entry.strip().lower() for entry in admin_ids if entry.strip()]
    rows = conn.execute(
        """
        SELECT lower(email) AS email FROM app_users
        WHERE status = 'approved'
            AND (is_admin OR lower(id) = ANY(%s) OR lower(email) = ANY(%s))
        """,
        (ids, ids),
    ).fetchall()
    emails = {row["email"] for row in rows}
    emails.update(entry for entry in ids if "@" in entry)
    return sorted(emails)


def move_pending_user_to_company(
    conn: psycopg.Connection,
    *,
    account_id: str,
    company_id: str,
) -> dict | None:
    """Put a pending account into an existing organisation as a member.

    The organisation it created at sign-up is deleted when nothing else uses
    it, so approving "same as X" leaves no empty duplicate behind. Returns the
    account, or None when the account is not pending or the target is not an
    organisation.
    """
    account = get_app_user(conn, account_id)
    target = get_company(conn, company_id)
    if not account or account.get("status") != "pending" or not target or target.get("kind") != "organisation":
        return None
    old_company_id = account["company_id"]
    if old_company_id == company_id:
        return account
    now = utc_now()
    conn.execute(
        "UPDATE app_users SET company_id = %s, org_role = 'member', updated_at = %s WHERE id = %s",
        (company_id, now, account_id),
    )
    conn.execute(
        """
        DELETE FROM companies c
        WHERE c.id = %s
            AND NOT EXISTS (SELECT 1 FROM app_users u WHERE u.company_id = c.id)
            AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.company_id = c.id)
        """,
        (old_company_id,),
    )
    conn.commit()
    return get_app_user(conn, account_id)


def update_app_user_status(
    conn: psycopg.Connection,
    *,
    account_id: str,
    status: str,
) -> dict | None:
    now = utc_now()
    conn.execute(
        """
        UPDATE app_users
        SET status = %s, status_updated_at = %s, updated_at = %s
        WHERE id = %s
        """,
        (status, now, now, account_id),
    )
    conn.commit()
    return get_app_user(conn, account_id)


def update_app_user_password(
    conn: psycopg.Connection,
    *,
    account_id: str,
    password_hash: str,
) -> dict | None:
    now = utc_now()
    conn.execute(
        """
        UPDATE app_users
        SET password_hash = %s, password_changed_at = %s, updated_at = %s
        WHERE id = %s
        """,
        (password_hash, now, now, account_id),
    )
    conn.commit()
    return get_app_user(conn, account_id)


def get_company_theme_for_user(conn: psycopg.Connection, user_id: str) -> dict | None:
    row = conn.execute(
        """
        SELECT c.name AS company_name, c.logo_url, c.primary_color, c.secondary_color, c.accent_color
        FROM app_users u
        JOIN companies c ON c.id = u.company_id
        WHERE u.id = %s
        """,
        (user_id,),
    ).fetchone()
    return row_to_dict(row)


# ── Public sign-up: settings, invites, email tokens, agreements ───────────

def get_app_setting(conn: psycopg.Connection, key: str, default=None):
    row = conn.execute("SELECT value FROM app_settings WHERE key = %s", (key,)).fetchone()
    return row["value"] if row else default


def set_app_setting(conn: psycopg.Connection, key: str, value, *, updated_by: str | None) -> None:
    conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_by, updated_at)
        VALUES (%s, %s::jsonb, %s, %s)
        ON CONFLICT (key) DO UPDATE
        SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = EXCLUDED.updated_at
        """,
        (key, json.dumps(value), updated_by, utc_now()),
    )
    conn.commit()


def release_email_verification(conn: psycopg.Connection) -> int:
    """Let accounts still waiting to verify their email in, once verification is switched off."""
    cursor = conn.execute(
        """
        UPDATE app_users
        SET email_verification_required = FALSE, updated_at = %s
        WHERE email_verification_required AND email_verified_at IS NULL
        """,
        (utc_now(),),
    )
    conn.commit()
    return cursor.rowcount


def create_company_invite(
    conn: psycopg.Connection,
    *,
    invite_id: str,
    company_id: str,
    token_hash: str,
    created_by: str,
    expires_at: datetime,
) -> dict:
    row = conn.execute(
        """
        INSERT INTO company_invites (id, company_id, token_hash, created_by, created_at, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id, company_id, created_by, created_at, expires_at
        """,
        (invite_id, company_id, token_hash, created_by, utc_now(), expires_at),
    ).fetchone()
    conn.commit()
    return dict(row)


_OPEN_INVITE = "i.accepted_at IS NULL AND i.revoked_at IS NULL AND i.expires_at > now()"


def get_open_invite(conn: psycopg.Connection, token_hash: str) -> dict | None:
    row = conn.execute(
        f"""
        SELECT i.id, i.company_id, i.expires_at, c.name AS company_name, c.logo_url AS company_logo_url
        FROM company_invites i
        JOIN companies c ON c.id = i.company_id
        WHERE i.token_hash = %s AND c.kind = 'organisation' AND {_OPEN_INVITE}
        """,
        (token_hash,),
    ).fetchone()
    return row_to_dict(row)


def claim_company_invite(conn: psycopg.Connection, *, token_hash: str) -> dict | None:
    """Mark an open invite used, without committing.

    The caller creates the account in the same transaction and then calls
    set_invite_accepted_by, so a failed sign-up rolls the claim back, and two
    people using one link at once cannot both get in: the second UPDATE waits on
    the first's row lock and then no longer matches.
    """
    row = conn.execute(
        f"""
        UPDATE company_invites i
        SET accepted_at = now()
        FROM companies c
        WHERE c.id = i.company_id
            AND i.token_hash = %s AND c.kind = 'organisation' AND {_OPEN_INVITE}
        RETURNING i.id, i.company_id, c.name AS company_name
        """,
        (token_hash,),
    ).fetchone()
    return row_to_dict(row)


def set_invite_accepted_by(conn: psycopg.Connection, *, invite_id: str, user_id: str) -> None:
    conn.execute(
        "UPDATE company_invites SET accepted_by = %s WHERE id = %s",
        (user_id, invite_id),
    )


def list_open_company_invites(conn: psycopg.Connection, company_id: str) -> list[dict]:
    rows = conn.execute(
        f"""
        SELECT i.id, i.created_at, i.expires_at, i.created_by,
            COALESCE(u.display_name, u.username, u.email) AS created_by_name
        FROM company_invites i
        LEFT JOIN app_users u ON u.id = i.created_by
        WHERE i.company_id = %s AND {_OPEN_INVITE}
        ORDER BY i.created_at DESC
        """,
        (company_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def revoke_company_invite(conn: psycopg.Connection, *, company_id: str, invite_id: str) -> bool:
    cursor = conn.execute(
        f"""
        UPDATE company_invites i
        SET revoked_at = now()
        WHERE i.id = %s AND i.company_id = %s AND {_OPEN_INVITE}
        """,
        (invite_id, company_id),
    )
    conn.commit()
    return cursor.rowcount > 0


def create_email_token(
    conn: psycopg.Connection,
    *,
    user_id: str,
    purpose: str,
    token_hash: str,
    expires_at: datetime,
) -> None:
    """Store a new emailed-link token; any older unused one for the same purpose stops working."""
    now = utc_now()
    conn.execute(
        """
        UPDATE email_tokens
        SET used_at = %s
        WHERE user_id = %s AND purpose = %s AND used_at IS NULL
        """,
        (now, user_id, purpose),
    )
    conn.execute(
        """
        INSERT INTO email_tokens (user_id, purpose, token_hash, created_at, expires_at)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (user_id, purpose, token_hash, now, expires_at),
    )
    conn.commit()


def use_email_token(conn: psycopg.Connection, *, token_hash: str, purpose: str) -> str | None:
    """Spend a token once; returns its user id, or None if unknown, used or expired."""
    row = conn.execute(
        """
        UPDATE email_tokens
        SET used_at = now()
        WHERE token_hash = %s AND purpose = %s AND used_at IS NULL AND expires_at > now()
        RETURNING user_id
        """,
        (token_hash, purpose),
    ).fetchone()
    conn.commit()
    return row["user_id"] if row else None


def mark_email_verified(conn: psycopg.Connection, user_id: str) -> None:
    now = utc_now()
    conn.execute(
        """
        UPDATE app_users
        SET email_verified_at = COALESCE(email_verified_at, %s), updated_at = %s
        WHERE id = %s
        """,
        (now, now, user_id),
    )
    conn.commit()


def record_user_agreements(
    conn: psycopg.Connection,
    *,
    user_id: str,
    decisions: dict[str, tuple[str, bool]],
    commit: bool = True,
) -> None:
    """Append one row per agreement: {agreement: (version, accepted)}."""
    now = utc_now()
    for agreement, (version, accepted) in decisions.items():
        conn.execute(
            """
            INSERT INTO user_agreements (user_id, agreement, version, accepted, created_at)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (user_id, agreement, version, bool(accepted), now),
        )
    if commit:
        conn.commit()


def get_latest_user_agreements(conn: psycopg.Connection, user_id: str) -> dict[str, dict]:
    rows = conn.execute(
        """
        SELECT DISTINCT ON (agreement) agreement, version, accepted, created_at
        FROM user_agreements
        WHERE user_id = %s
        ORDER BY agreement, id DESC
        """,
        (user_id,),
    ).fetchall()
    return {row["agreement"]: dict(row) for row in rows}


def list_company_members(conn: psycopg.Connection, company_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, username, email, display_name, org_role, status, created_at
        FROM app_users
        WHERE company_id = %s AND status <> 'removed'
        ORDER BY (org_role = 'owner') DESC, created_at ASC
        """,
        (company_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def update_company_identity(
    conn: psycopg.Connection,
    *,
    company_id: str,
    name: str | None = None,
    kind: str | None = None,
    logo_url: str | None = None,
) -> dict | None:
    conn.execute(
        """
        UPDATE companies
        SET name = COALESCE(%s, name),
            kind = COALESCE(%s, kind),
            logo_url = COALESCE(%s, logo_url),
            updated_at = %s
        WHERE id = %s
        """,
        (name, kind, logo_url, utc_now(), company_id),
    )
    conn.commit()
    return get_company(conn, company_id)


def set_company_owner(conn: psycopg.Connection, *, account_id: str) -> dict | None:
    """Make an account the only owner of its company."""
    account = get_app_user(conn, account_id)
    if not account:
        return None
    now = utc_now()
    conn.execute(
        """
        UPDATE app_users
        SET org_role = CASE WHEN id = %s THEN 'owner' ELSE 'member' END, updated_at = %s
        WHERE company_id = %s AND (id = %s OR org_role = 'owner')
        """,
        (account_id, now, account["company_id"], account_id),
    )
    conn.commit()
    return get_app_user(conn, account_id)


def move_user_to_personal_workspace(
    conn: psycopg.Connection,
    *,
    account_id: str,
    company_id: str,
) -> dict | None:
    """Take a member out of an organisation, keeping their account and documents.

    Their documents and samples leave the organisation's projects with them, and
    they land in a new personal workspace of their own.
    """
    account = get_app_user(conn, account_id)
    if not account or account["company_id"] != company_id:
        return None
    now = utc_now()
    personal_id = uuid.uuid4().hex
    conn.execute(
        """
        INSERT INTO companies (id, name, kind, created_at, updated_at)
        VALUES (%s, %s, 'personal', %s, %s)
        """,
        (
            personal_id,
            account.get("display_name") or account.get("username") or account["email"],
            now,
            now,
        ),
    )
    for table in ("documents", "samples"):
        conn.execute(
            f"""
            UPDATE {table}
            SET project_id = NULL, updated_at = %s
            WHERE user_id = %s
                AND project_id IN (SELECT id FROM projects WHERE company_id = %s)
            """,
            (now, account_id, company_id),
        )
    conn.execute(
        """
        UPDATE samples
        SET sample_group_id = NULL, updated_at = %s
        WHERE user_id = %s
            AND sample_group_id IN (
                SELECT sg.id FROM sample_groups sg
                JOIN projects p ON p.id = sg.project_id
                WHERE p.company_id = %s
            )
        """,
        (now, account_id, company_id),
    )
    conn.execute(
        """
        UPDATE app_users
        SET company_id = %s, org_role = 'owner', updated_at = %s
        WHERE id = %s
        """,
        (personal_id, now, account_id),
    )
    conn.commit()
    return get_app_user(conn, account_id)


def count_recent_processing_jobs(conn: psycopg.Connection, *, user_id: str, hours: int = 24) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS job_count
        FROM processing_jobs
        WHERE user_id = %s AND created_at > now() - make_interval(hours => %s)
        """,
        (user_id, hours),
    ).fetchone()
    return int(row["job_count"] or 0)


def stored_bytes_for_user(conn: psycopg.Connection, user_id: str) -> int:
    """Bytes of every file the account has uploaded and not deleted."""
    row = conn.execute(
        "SELECT COALESCE(SUM(file_size), 0) AS total FROM documents WHERE user_id = %s",
        (user_id,),
    ).fetchone()
    return int(row["total"])


def delete_app_user_permanently(conn: psycopg.Connection, account_id: str) -> dict | None:
    """Erase an account and everything it uploaded (GDPR erasure).

    A workspace or organisation goes with its last member, since every sign-up
    now creates an organisation that may carry the person's own name. With other
    members left, the organisation and its projects stay; only this person's
    data is deleted.
    Returns the stored PDF paths for the caller to remove from disk.
    """
    account = get_app_user(conn, account_id)
    if not account:
        return None
    if account.get("is_admin"):
        raise ValueError("Adminaccounts kunnen niet worden verwijderd.")

    company = get_company(conn, account["company_id"]) or {}
    others = conn.execute(
        "SELECT 1 FROM app_users WHERE company_id = %s AND id <> %s LIMIT 1",
        (account["company_id"], account_id),
    ).fetchone()
    if company and not others:
        result = delete_company(conn, account["company_id"])
        if result is not None:
            conn.execute("DELETE FROM user_activity_log WHERE user_id = %s", (account_id,))
            conn.commit()
        return result

    stored_paths = [
        row["stored_path"]
        for row in conn.execute(
            "SELECT stored_path FROM documents WHERE user_id = %s",
            (account_id,),
        ).fetchall()
        if row.get("stored_path")
    ]
    conn.execute("DELETE FROM documents WHERE user_id = %s", (account_id,))
    conn.execute("DELETE FROM samples WHERE user_id = %s", (account_id,))
    conn.execute("DELETE FROM user_activity_log WHERE user_id = %s", (account_id,))
    conn.execute("DELETE FROM app_users WHERE id = %s", (account_id,))
    conn.commit()
    return {"company": company, "stored_paths": stored_paths}


# ── Merge layer DB functions ──────────────────────────────────────────────

def get_extracted_params_for_project(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
) -> list[dict]:
    """
    Load all extracted_parameters rows (with source_format) for every document
    in the given project.  Returns a flat list of dicts including document_id
    and source_format so the merger can group and classify them.
    """
    rows = conn.execute(
        """
        SELECT ep.document_id, ep.sample_id, ep.parameter, ep.value, ep.unit,
               ep.source_format
        FROM extracted_parameters ep
        JOIN documents d ON d.id = ep.document_id
        WHERE ep.user_id = %s
          AND d.project_id = %s
        ORDER BY ep.document_id, ep.sample_id, ep.id
        """,
        (user_id, project_id),
    ).fetchall()
    return [dict(r) for r in rows]


def upsert_merge_sample(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_id: str,
    display_name: str,
    project_id: str | None,
    merge_status: str,
    merge_metadata: dict,
    source_document_ids: list[str],
) -> None:
    """
    Insert or update a (potentially merged) sample record.

    merge_status values:
      standalone         – WBO-only sample, scores alone (no supplement matched)
      approved           – merged sample (WBO + supplement), scored from both
      unmatched_orphan   – supplement with no WBO partner
                           (Case A: not scored; Cases B/C/D: scored solo)
      failed_mv_recovery – Case D: envelope cover parse failed; do NOT auto-score
      pairing_conflict   – part of a match the user has to resolve (two
                           reports claim the same sample)
    Samples stored before 2026-11 may still read pending_approval until their
    project is paired again.
    A name the user chose (display_name_is_custom) is kept.
    """
    now = utc_now()
    conn.execute(
        """
        INSERT INTO samples (
            id, user_id, display_name, project_id, merge_status, merge_metadata,
            created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (id, user_id) DO UPDATE SET
            display_name   = CASE
                WHEN samples.display_name_is_custom THEN samples.display_name
                ELSE excluded.display_name
            END,
            merge_status   = excluded.merge_status,
            merge_metadata = excluded.merge_metadata,
            updated_at     = excluded.updated_at
        """,
        (
            sample_id, user_id, display_name, project_id,
            merge_status, json.dumps(merge_metadata),
            now, now,
        ),
    )
    add_sample_sources(conn, user_id=user_id, sample_id=sample_id, document_ids=source_document_ids)


def add_sample_sources(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_id: str,
    document_ids: list[str],
) -> None:
    """Link a sample to its source documents (existing links are kept)."""
    now = utc_now()
    for doc_id in document_ids:
        conn.execute(
            """
            INSERT INTO sample_sources (sample_id, user_id, document_id, created_at)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (sample_id, user_id, document_id) DO NOTHING
            """,
            (sample_id, user_id, doc_id, now),
        )


@contextmanager
def project_pairing_lock(conn: psycopg.Connection, *, user_id: str, project_id: str):
    """Let one session at a time pair a project.

    Two documents of one project can finish processing at the same moment;
    both then pair the project. A session-level advisory lock (not a
    transaction-level one) is used because the scoring helpers commit as
    they go.
    """
    key = f"pair-project:{user_id}:{project_id}"
    conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (key,))
    try:
        yield
    finally:
        conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (key,))
        conn.commit()


def list_project_merged_samples(
    conn: psycopg.Connection,
    *,
    user_id: str,
    project_id: str,
) -> list[dict]:
    """Merged samples built from a document of the project (either side)."""
    return conn.execute(
        """
        SELECT s.id, s.display_name, s.merge_status, s.merge_metadata
        FROM samples s
        WHERE s.user_id = %s
          AND s.merge_metadata ? 'wbo_document_id'
          AND EXISTS (
              SELECT 1 FROM documents d
              WHERE d.user_id = s.user_id AND d.project_id = %s
                AND d.id IN (s.merge_metadata->>'wbo_document_id',
                             s.merge_metadata->>'supplement_document_id')
          )
        """,
        (user_id, project_id),
    ).fetchall()


def list_merged_samples_for_document(
    conn: psycopg.Connection,
    *,
    user_id: str,
    document_id: str,
) -> list[str]:
    """Ids of merged samples built from the document (either side)."""
    rows = conn.execute(
        """
        SELECT id FROM samples
        WHERE user_id = %s
          AND (merge_metadata->>'wbo_document_id' = %s
               OR merge_metadata->>'supplement_document_id' = %s)
        """,
        (user_id, document_id, document_id),
    ).fetchall()
    return [row["id"] for row in rows]


def delete_merged_sample(conn: psycopg.Connection, *, user_id: str, sample_id: str) -> None:
    """Remove a merged sample whose pairing no longer holds.

    Its value corrections are kept: the merged id is derived from the two
    samples, so if the pair is made again the corrections apply again.
    """
    for table in ("scored_parameters", "value_provenance", "sample_sources"):
        conn.execute(f"DELETE FROM {table} WHERE user_id = %s AND sample_id = %s", (user_id, sample_id))
    conn.execute("DELETE FROM samples WHERE user_id = %s AND id = %s", (user_id, sample_id))


def clear_pairing_conflict_status(
    conn: psycopg.Connection,
    *,
    user_id: str,
    sample_ids: list[str],
) -> None:
    """Drop the conflict flag from samples that are now paired."""
    if sample_ids:
        conn.execute(
            """
            UPDATE samples SET merge_status = 'standalone', updated_at = %s
            WHERE user_id = %s AND id = ANY(%s::text[]) AND merge_status = 'pairing_conflict'
            """,
            (utc_now(), user_id, list(sample_ids)),
        )


def list_pair_choices(conn: psycopg.Connection, *, user_id: str, project_id: str) -> list[dict]:
    """The user's pairing choices whose two documents are both in the project."""
    return conn.execute(
        """
        SELECT c.wbo_document_id, c.wbo_sample_id, c.supplement_document_id,
               c.supplement_sample_id, c.choice
        FROM sample_pair_choices c
        JOIN documents w ON w.id = c.wbo_document_id AND w.user_id = c.user_id
        JOIN documents s ON s.id = c.supplement_document_id AND s.user_id = c.user_id
        WHERE c.user_id = %s AND w.project_id = %s AND s.project_id = %s
        ORDER BY c.created_at
        """,
        (user_id, project_id, project_id),
    ).fetchall()


def set_pair_choice(
    conn: psycopg.Connection,
    *,
    user_id: str,
    wbo_document_id: str,
    wbo_sample_id: str,
    supplement_document_id: str,
    supplement_sample_id: str,
    choice: str,
) -> None:
    """Record 'pair' or 'separate' for two samples; 'auto' removes the choice
    so the automatic matching decides again."""
    key = (user_id, wbo_document_id, wbo_sample_id, supplement_document_id, supplement_sample_id)
    if choice == "auto":
        conn.execute(
            """
            DELETE FROM sample_pair_choices
            WHERE user_id = %s AND wbo_document_id = %s AND wbo_sample_id = %s
              AND supplement_document_id = %s AND supplement_sample_id = %s
            """,
            key,
        )
    else:
        conn.execute(
            """
            INSERT INTO sample_pair_choices (
                user_id, wbo_document_id, wbo_sample_id,
                supplement_document_id, supplement_sample_id, choice, created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, wbo_document_id, wbo_sample_id,
                         supplement_document_id, supplement_sample_id)
            DO UPDATE SET choice = excluded.choice, created_at = excluded.created_at
            """,
            (*key, choice, utc_now()),
        )
    conn.commit()


# ── AI checks (advice for the admin; see services/ai_checks.py) ─────────────

def insert_ai_check(
    conn: psycopg.Connection,
    *,
    kind: str,
    document_id: str | None = None,
    run_id: str | None = None,
    reasons: list[str] | None = None,
    status: str = "running",
) -> str:
    check_id = uuid.uuid4().hex
    conn.execute(
        """
        INSERT INTO ai_checks (id, kind, document_id, run_id, reasons, status, created_at)
        VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)
        """,
        (check_id, kind, document_id, run_id, json.dumps(reasons or []), status, utc_now()),
    )
    conn.commit()
    return check_id


def finish_ai_check(
    conn: psycopg.Connection,
    check_id: str,
    *,
    status: str,
    model: str | None = None,
    calls: int = 0,
    summary: dict | None = None,
    narrative: str | None = None,
    error: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE ai_checks
        SET status = %s, model = %s, calls = %s, summary = %s::jsonb,
            narrative = %s, error = %s, finished_at = %s
        WHERE id = %s
        """,
        (status, model, calls, json.dumps(summary or {}, default=str), narrative, error,
         utc_now(), check_id),
    )
    conn.commit()


_AI_CHECK_COLUMNS = """
    a.*, d.title AS document_title, d.original_name, d.user_id AS document_user_id
    FROM ai_checks a
    LEFT JOIN documents d ON d.id = a.document_id
"""


def list_ai_checks(
    conn: psycopg.Connection, *, limit: int = 50, kind: str | None = None,
) -> list[dict]:
    rows = conn.execute(
        f"""
        SELECT {_AI_CHECK_COLUMNS}
        WHERE (%s::text IS NULL OR a.kind = %s)
        ORDER BY a.created_at DESC
        LIMIT %s
        """,
        (kind, kind, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def get_ai_check(conn: psycopg.Connection, check_id: str) -> dict | None:
    row = conn.execute(f"SELECT {_AI_CHECK_COLUMNS} WHERE a.id = %s", (check_id,)).fetchone()
    return row_to_dict(row)


def mark_ai_check_reviewed(conn: psycopg.Connection, check_id: str, reviewed_by: str) -> bool:
    cursor = conn.execute(
        "UPDATE ai_checks SET reviewed_by = %s, reviewed_at = %s WHERE id = %s",
        (reviewed_by, utc_now(), check_id),
    )
    conn.commit()
    return cursor.rowcount > 0


def ai_calls_last_24h(conn: psycopg.Connection) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(SUM(calls), 0) AS calls FROM ai_checks
        WHERE created_at >= NOW() - INTERVAL '24 hours'
        """
    ).fetchone()
    return int(row["calls"] or 0)


def last_ai_check_at(conn: psycopg.Connection, kind: str) -> datetime | None:
    row = conn.execute(
        "SELECT MAX(created_at) AS at FROM ai_checks WHERE kind = %s", (kind,),
    ).fetchone()
    return row["at"] if row else None


def ai_fingerprint_seen(conn: psycopg.Connection, fingerprint: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM ai_layout_fingerprints WHERE fingerprint = %s", (fingerprint,),
    ).fetchone()
    return row is not None


def remember_ai_fingerprint(
    conn: psycopg.Connection,
    *,
    fingerprint: str,
    fmt: str,
    unknown_names: list[str],
    document_id: str | None,
) -> None:
    conn.execute(
        """
        INSERT INTO ai_layout_fingerprints (fingerprint, format, unknown_names, first_document_id, first_seen)
        VALUES (%s, %s, %s::jsonb, %s, %s)
        ON CONFLICT (fingerprint) DO NOTHING
        """,
        (fingerprint, fmt, json.dumps(unknown_names), document_id, utc_now()),
    )
    conn.commit()


def get_document_extracted_rows(conn: psycopg.Connection, document_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT sample_id, parameter, value, unit, source_format
        FROM extracted_parameters
        WHERE document_id = %s
        ORDER BY id
        """,
        (document_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def ai_spot_check_candidates(conn: psycopg.Connection, *, days: int, limit: int) -> list[dict]:
    """Random processed documents from the last `days` days that no AI check has
    looked at yet."""
    rows = conn.execute(
        """
        SELECT d.id AS document_id, d.stored_path, d.selected_pages,
               (SELECT r.id FROM processing_runs r WHERE r.document_id = d.id
                ORDER BY r.created_at DESC LIMIT 1) AS run_id
        FROM documents d
        WHERE d.status = 'processed'
          AND d.source_type = 'pdf'
          AND d.updated_at >= NOW() - make_interval(days => %s)
          AND EXISTS (SELECT 1 FROM extracted_parameters ep WHERE ep.document_id = d.id)
          AND NOT EXISTS (SELECT 1 FROM ai_checks a WHERE a.document_id = d.id
                          AND a.status IN ('ok', 'flagged'))
        ORDER BY random()
        LIMIT %s
        """,
        (days, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def ai_system_stats(conn: psycopg.Connection, *, hours: int = 24) -> dict:
    """Plain counts over the last `hours` for the daily report."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    runs = conn.execute(
        "SELECT status, COUNT(*) AS n FROM processing_runs WHERE created_at >= %s GROUP BY status",
        (since,),
    ).fetchall()
    routes = conn.execute(
        """
        SELECT route, COUNT(*) AS n
        FROM processing_runs r,
             jsonb_array_elements_text(COALESCE(r.summary->'parser_routes', '[]'::jsonb)) AS route
        WHERE r.created_at >= %s
        GROUP BY route
        """,
        (since,),
    ).fetchall()
    provenance = conn.execute(
        """
        SELECT status, COUNT(*) AS n FROM value_provenance
        WHERE created_at >= %s AND status IS NOT NULL AND status <> 'ok'
        GROUP BY status
        """,
        (since,),
    ).fetchall()
    unmatched = conn.execute(
        """
        SELECT extracted_parameter, COUNT(*) AS n FROM value_provenance
        WHERE created_at >= %s AND status = 'no_match'
        GROUP BY extracted_parameter ORDER BY n DESC LIMIT 15
        """,
        (since,),
    ).fetchall()
    parser_errors = conn.execute(
        """
        SELECT e.metadata->>'format' AS format, e.metadata->>'error' AS error, COUNT(*) AS n
        FROM processing_run_events e
        WHERE e.created_at >= %s AND e.stage = 'deterministic_parser' AND e.event_type = 'error'
        GROUP BY 1, 2 ORDER BY n DESC LIMIT 10
        """,
        (since,),
    ).fetchall()
    checks = conn.execute(
        """
        SELECT kind, status, COUNT(*) AS n FROM ai_checks
        WHERE created_at >= %s AND kind <> 'daily_report'
        GROUP BY kind, status
        """,
        (since,),
    ).fetchall()
    return {
        "hours": hours,
        "runs_by_status": {r["status"]: r["n"] for r in runs},
        "parser_routes": {r["route"]: r["n"] for r in routes},
        "non_ok_value_statuses": {r["status"]: r["n"] for r in provenance},
        "top_unmatched_names": {r["extracted_parameter"]: r["n"] for r in unmatched},
        "parser_errors": [dict(r) for r in parser_errors],
        "ai_checks": [dict(r) for r in checks],
    }
