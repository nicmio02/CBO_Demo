"""Checks for PDF uploads: streamed to disk, refused cleanly, nothing left behind.

    CBC_TEST_DATABASE_URL=postgresql://... .venv/bin/python -m backend.tests.test_uploads

Needs an empty, throwaway Postgres database: the schema is created in it and
the account and document tables are emptied first. It refuses to run against
the database in CBC_DATABASE_URL. Files go to a temporary upload folder.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import sys
import tempfile
import tracemalloc
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

TEST_URL = os.environ.get("CBC_TEST_DATABASE_URL", "")
if not TEST_URL:
    print("Set CBC_TEST_DATABASE_URL to an empty throwaway database.")
    sys.exit(2)
if TEST_URL == os.environ.get("CBC_DATABASE_URL"):
    print("CBC_TEST_DATABASE_URL must not be the app's own database.")
    sys.exit(2)
_UPLOADS = tempfile.TemporaryDirectory(prefix="cbc-upload-test-")
os.environ["CBC_DATABASE_URL"] = TEST_URL
# Set before backend/.env is loaded, which never overrides what is already set.
os.environ["CBC_ENV"] = "test"
os.environ["CBC_ALLOW_LOCAL_AUTH"] = "0"
os.environ["CBC_LOCAL_JWT_SECRET"] = "upload-test-secret-0123456789abcdef"
os.environ["CBC_UPLOAD_DIR"] = _UPLOADS.name
os.environ["CBC_STORAGE_QUOTA_MB"] = "8"
os.environ["GEMINI_KEY"] = ""

from fastapi import UploadFile  # noqa: E402
import pymupdf  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app.api import deps  # noqa: E402
from backend.app.api.routes import documents  # noqa: E402
from backend.app.database import create_company_user, get_conn  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.security import hash_password  # noqa: E402
from backend.app.services.files import save_logo_upload, save_pdf_upload  # noqa: E402
from starlette.datastructures import Headers  # noqa: E402

client = TestClient(app)
UPLOAD_DIR = Path(_UPLOADS.name)
MB = 1024 * 1024


def _check(label: str, ok: bool) -> int:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    return int(not ok)


def _reset_database() -> None:
    with get_conn() as conn:
        for table in (
            "user_agreements", "processing_jobs", "documents", "samples",
            "user_activity_log", "app_users", "companies",
        ):
            conn.execute(f"DELETE FROM {table}")
        conn.execute(
            "INSERT INTO companies (id, name, created_at, updated_at) VALUES ('co-1', 'Co', now(), now())"
        )
        conn.commit()
        for account_id, email, is_admin in (
            ("user-1", "user@example.com", False),
            ("admin-1", "admin@example.com", True),
        ):
            create_company_user(
                conn,
                account_id=account_id,
                company_id="co-1",
                username=email,
                email=email,
                password_hash=hash_password("password-123"),
                is_admin=is_admin,
            )
    deps.forget_cached_account()


def _token(email: str = "user@example.com") -> str:
    response = client.post(
        "/api/auth/local/login",
        json={"email": email, "password": "password-123", "accept_data_agreement": True},
    )
    return response.json()["access_token"]


def _upload(token: str, content: bytes, name: str = "report.pdf"):
    return client.post(
        "/api/documents",
        headers={"Authorization": f"Bearer {token}"},
        data={"title": name},
        files={"file": (name, content, "application/pdf")},
    )


def _files_on_disk() -> list[Path]:
    return sorted(path for path in UPLOAD_DIR.rglob("*") if path.is_file())


def _pdf(size: int, seed: bytes = b"a") -> bytes:
    """Bytes that pass the PDF header check; uploads are not parsed on arrival."""
    header = b"%PDF-1.4\n"
    body = (hashlib.sha256(seed).digest() * (size // 32 + 1))[: size - len(header)]
    return header + body


def check_uploads(token: str) -> int:
    failures = 0

    # Larger than one chunk, so the streaming path joins several reads.
    content = _pdf(int(2.5 * MB))
    response = _upload(token, content)
    failures += _check("a PDF of several chunks is accepted", response.status_code == 200)
    stored = _files_on_disk()
    failures += _check(
        "the stored file is byte-for-byte the upload",
        len(stored) == 1 and stored[0].read_bytes() == content,
    )
    with get_conn() as conn:
        row = conn.execute(
            "SELECT content_hash, file_size FROM documents WHERE id = %s", (response.json()["id"],)
        ).fetchone()
    failures += _check(
        "its hash and size are recorded",
        row is not None
        and row["content_hash"] == hashlib.sha256(content).hexdigest()
        and row["file_size"] == len(content),
    )

    again = _upload(token, content, name="same-again.pdf")
    failures += _check(
        "the same file again is reported as a duplicate",
        again.status_code == 200 and again.json().get("duplicate_of") == response.json()["id"],
    )
    failures += _check("and leaves no second copy on disk", len(_files_on_disk()) == 1)

    not_pdf = _upload(token, b"hello, this is not a pdf" * 100)
    failures += _check("a file that is not a PDF is refused with 400", not_pdf.status_code == 400)
    empty = _upload(token, b"")
    failures += _check("an empty file is refused with 400", empty.status_code == 400)

    original_cap = documents.MAX_UPLOAD_BYTES
    documents.MAX_UPLOAD_BYTES = 3 * MB
    try:
        too_big = _upload(token, _pdf(4 * MB, seed=b"b"))
    finally:
        documents.MAX_UPLOAD_BYTES = original_cap
    failures += _check("a file over the size cap is refused with 413", too_big.status_code == 413)
    failures += _check("refused uploads leave no file behind", len(_files_on_disk()) == 1)
    return failures


def _real_pdf(pages: int) -> bytes:
    document = pymupdf.open()
    for _ in range(pages):
        document.new_page()
    content = document.tobytes()
    document.close()
    return content


def check_page_cap(token: str) -> int:
    failures = 0
    before = len(_files_on_disk())
    original_cap = documents.MAX_UPLOAD_PAGES
    documents.MAX_UPLOAD_PAGES = 5
    try:
        at_cap = _upload(token, _real_pdf(5), name="five.pdf")
        over_cap = _upload(token, _real_pdf(6), name="six.pdf")
    finally:
        documents.MAX_UPLOAD_PAGES = original_cap
    failures += _check("a PDF at the page cap is accepted", at_cap.status_code == 200)
    failures += _check(
        "a PDF over the page cap is refused with 413",
        over_cap.status_code == 413 and "6 pagina's" in over_cap.json().get("detail", ""),
    )
    failures += _check("and leaves no file behind", len(_files_on_disk()) == before + 1)
    return failures


def check_storage(token: str) -> int:
    """The account's quota is 8 MB here (CBC_STORAGE_QUOTA_MB above)."""
    failures = 0
    with get_conn() as conn:
        used = conn.execute(
            "SELECT COALESCE(SUM(file_size), 0) AS total FROM documents WHERE user_id = 'user-1'"
        ).fetchone()["total"]
    before = len(_files_on_disk())
    within = _upload(token, _pdf(8 * MB - used - 1024, seed=b"d"), name="fills-quota.pdf")
    failures += _check("an upload that fits in the storage quota is accepted", within.status_code == 200)
    over = _upload(token, _pdf(64 * 1024, seed=b"e"), name="one-too-many.pdf")
    failures += _check(
        "an upload past the storage quota is refused with 413",
        over.status_code == 413 and "8 MB" in over.json().get("detail", ""),
    )
    failures += _check("and leaves no file behind", len(_files_on_disk()) == before + 1)
    admin = _upload(_token("admin@example.com"), _pdf(64 * 1024, seed=b"f"), name="admin.pdf")
    failures += _check("an admin is not held to the quota", admin.status_code == 200)

    original_floor = documents.MIN_FREE_DISK_BYTES
    documents.MIN_FREE_DISK_BYTES = 1024**5
    try:
        disk_full = _upload(_token("admin@example.com"), _pdf(64 * 1024, seed=b"g"), name="disk.pdf")
    finally:
        documents.MIN_FREE_DISK_BYTES = original_floor
    failures += _check("an upload is refused with 507 when the disk is nearly full", disk_full.status_code == 507)
    failures += _check("and leaves no file behind", len(_files_on_disk()) == before + 2)
    return failures


def check_memory(_token: str) -> int:
    """A large upload is copied in chunks, never held whole in memory."""
    size = 40 * MB
    with tempfile.TemporaryDirectory(prefix="cbc-upload-mem-") as folder:
        source = Path(folder) / "big.pdf"
        source.write_bytes(_pdf(size, seed=b"c"))
        with source.open("rb") as handle:
            upload = UploadFile(file=handle, filename="big.pdf")
            tracemalloc.start()
            stored = asyncio.run(save_pdf_upload(Path(folder), "user-1", upload, max_bytes=50 * MB))
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
        copied = Path(stored["stored_path"]).stat().st_size == size
    return _check(
        f"a 40 MB upload peaks at {peak / MB:.1f} MB of memory (limit 5 MB)",
        copied and peak < 5 * MB,
    )


def _manual_entry(token: str, project_id: str, name: str):
    return client.post(
        "/api/documents/manual",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": name, "project_id": project_id, "samples": [{"name": name, "values": {"lutum": 12}}]},
    )


def _project(token: str, name: str) -> str:
    response = client.post("/api/projects", headers={"Authorization": f"Bearer {token}"}, json={"name": name})
    return response.json()["id"]


def _document_count() -> int:
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"]


def check_hand_entry_storage(token: str) -> int:
    """Hand-entered samples obey the same storage limits as PDFs.

    Runs after check_storage, which leaves user-1 within 64 KB of the 8 MB quota.
    """
    failures = 0
    with get_conn() as conn:
        conn.execute(
            "UPDATE documents SET file_size = file_size + %s WHERE id = ("
            "SELECT id FROM documents WHERE user_id = 'user-1' LIMIT 1)",
            (64 * 1024,),
        )
        conn.commit()
    files_before, documents_before = len(_files_on_disk()), _document_count()
    over = _manual_entry(token, _project(token, "Quota"), "MV-quota")
    failures += _check(
        "a hand entry past the storage quota is refused with 413",
        over.status_code == 413 and "8 MB" in over.json().get("detail", ""),
    )

    admin_token = _token("admin@example.com")
    original_floor = documents.MIN_FREE_DISK_BYTES
    documents.MIN_FREE_DISK_BYTES = 1024**5
    try:
        disk_full = _manual_entry(admin_token, _project(admin_token, "Disk"), "MV-disk")
    finally:
        documents.MIN_FREE_DISK_BYTES = original_floor
    failures += _check(
        "a hand entry is refused with 507 when the disk is nearly full",
        disk_full.status_code == 507,
    )
    failures += _check(
        "and neither stores a file or a document",
        len(_files_on_disk()) == files_before and _document_count() == documents_before,
    )
    return failures


def check_logo(_token: str) -> int:
    """An oversized logo is refused after reading only past the 2 MB cap."""
    failures = 0
    with tempfile.TemporaryDirectory(prefix="cbc-logo-") as folder:
        source = Path(folder) / "huge.png"
        source.write_bytes(b"\x89PNG" + b"0" * (40 * MB))
        with source.open("rb") as handle:
            upload = UploadFile(file=handle, filename="huge.png", headers=Headers({"content-type": "image/png"}))
            tracemalloc.start()
            try:
                asyncio.run(save_logo_upload(Path(folder), upload))
                refused = False
            except ValueError as exc:
                refused = "2 MB" in str(exc)
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
        failures += _check(
            f"a 40 MB logo is refused, peaking at {peak / MB:.1f} MB of memory (limit 5 MB)",
            refused and peak < 5 * MB,
        )
        small = Path(folder) / "small.png"
        small.write_bytes(b"\x89PNG" + b"0" * 1024)
        with small.open("rb") as handle:
            upload = UploadFile(file=handle, filename="small.png", headers=Headers({"content-type": "image/png"}))
            url = asyncio.run(save_logo_upload(Path(folder), upload))
        failures += _check("a small logo is still stored", url.startswith("/api/admin/logos/"))
    return failures


def main() -> int:
    _reset_database()
    token = _token()
    total = 0
    for title, check in (("Uploads", check_uploads), ("Page cap", check_page_cap), ("Storage", check_storage),
                         ("Hand-entry storage", check_hand_entry_storage), ("Memory", check_memory),
                         ("Logo", check_logo)):
        print(f"\n{title}:")
        total += check(token)
    print("\n" + ("PASS  uploads hold" if not total else f"{total} FAILURE(S)"))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
