from __future__ import annotations

import hashlib
from pathlib import Path
import re
import uuid

from fastapi import UploadFile
import pymupdf

LOGO_CONTENT_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}
MAX_LOGO_BYTES = 2 * 1024 * 1024


def content_hash(file_bytes: bytes) -> str:
    return hashlib.sha256(file_bytes).hexdigest()


def logo_dir(upload_dir: Path) -> Path:
    directory = upload_dir / "logos"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


async def save_logo_upload(upload_dir: Path, file: UploadFile) -> str:
    extension = LOGO_CONTENT_TYPES.get(file.content_type or "")
    if not extension:
        raise ValueError("Upload een PNG, JPG, WEBP of SVG logo.")

    # One byte past the cap is enough to tell it is too big; reading the whole
    # upload (nginx lets 200 MB through) could push the backend past its memory cap.
    content = await file.read(MAX_LOGO_BYTES + 1)
    if not content:
        raise ValueError("Het logo bestand is leeg.")
    if len(content) > MAX_LOGO_BYTES:
        raise ValueError("Logo mag maximaal 2 MB zijn.")

    filename = f"{uuid.uuid4().hex}{extension}"
    path = logo_dir(upload_dir) / filename
    path.write_bytes(content)
    return f"/api/admin/logos/{filename}"


def safe_filename(name: str) -> str:
    stem = Path(name).stem or "document"
    suffix = Path(name).suffix.lower() or ".pdf"
    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-") or "document"
    return f"{clean_stem[:80]}{suffix}"


UPLOAD_CHUNK_BYTES = 1024 * 1024
# Below this much free space uploads are refused and /health/full fails, so
# uploads cannot fill the disk the server (and possibly the database) needs.
MIN_FREE_DISK_BYTES = 1024**3
NOT_A_PDF = "Alleen PDF uploads worden ondersteund."
EMPTY_UPLOAD = "Het bestand is leeg."


class UploadRejected(Exception):
    """An upload refused before it is stored; the status and detail go to the client."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def save_pdf_upload(upload_dir: Path, user_id: str, upload: UploadFile, *, max_bytes: int) -> dict:
    """Stream an uploaded PDF into the user's folder, hashing it on the way.

    Reading in chunks keeps memory flat whatever the file size (the server has
    848 MB). Returns store_pdf's fields plus content_hash and file_size. A
    refused or interrupted upload leaves no file behind.
    """
    user_dir = upload_dir / safe_filename(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)
    file_id = uuid.uuid4().hex
    stored_name = f"{file_id}_{safe_filename(upload.filename or 'document.pdf')}"
    stored_path = user_dir / stored_name

    digest = hashlib.sha256()
    size = 0
    stored = False
    try:
        with stored_path.open("wb") as out:
            while chunk := await upload.read(UPLOAD_CHUNK_BYTES):
                # The content type is whatever the client claims, so the file
                # itself must look like a PDF before the parsers see it.
                if size == 0 and not chunk[:1024].lstrip().startswith(b"%PDF-"):
                    raise UploadRejected(400, NOT_A_PDF)
                size += len(chunk)
                if size > max_bytes:
                    raise UploadRejected(413, f"Het bestand is groter dan {max_bytes // (1024 * 1024)} MB.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise UploadRejected(400, EMPTY_UPLOAD)
        stored = True
    finally:
        if not stored:
            stored_path.unlink(missing_ok=True)

    return {
        "id": file_id,
        "stored_name": stored_name,
        "stored_path": str(stored_path),
        "content_hash": digest.hexdigest(),
        "file_size": size,
    }


def pdf_page_count(path: Path) -> int | None:
    """Pages in a PDF, or None when PyMuPDF cannot open it.

    Opening reads the page tree, not the pages, so this is cheap even for a
    large file. A file that does not open is left for processing to report as
    unreadable, as before the page cap existed.
    """
    try:
        with pymupdf.open(path) as document:
            return document.page_count
    except pymupdf.FileDataError:
        return None


def store_pdf(upload_dir: Path, user_id: str, original_name: str, file_bytes: bytes) -> dict:
    upload_dir.mkdir(parents=True, exist_ok=True)
    user_dir = upload_dir / safe_filename(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)

    file_id = uuid.uuid4().hex
    stored_name = f"{file_id}_{safe_filename(original_name)}"
    stored_path = user_dir / stored_name
    stored_path.write_bytes(file_bytes)

    return {
        "id": file_id,
        "stored_name": stored_name,
        "stored_path": str(stored_path),
    }
