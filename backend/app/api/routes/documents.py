from __future__ import annotations

import json
from pathlib import Path
import shutil
from urllib.parse import quote
import uuid

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse

from backend.app.api.deps import AuthContext, get_current_user, get_user_id
from backend.app.api.deps import activity_actor_metadata
from backend.app.core.config import get_settings
from backend.app.database import log_reprocess_activity_safely
from backend.app.database import (
    count_recent_processing_jobs,
    create_document,
    create_job,
    delete_document,
    stored_bytes_for_user,
    sweep_orphan_samples,
    get_document_by_id,
    get_conn,
    get_document,
    get_document_by_hash,
    get_project_for_user,
    get_latest_job_for_document,
    list_document_pages,
    list_document_samples,
    list_all_documents,
    list_documents,
    log_user_activity,
    replace_document_pages,
    update_document_settings,
)
from backend.app.models import (
    DocumentOut,
    DocumentPageOut,
    DocumentsProjectUpdate,
    DocumentUpdate,
    JobOut,
    ManualEntryIn,
    ProcessDocumentRequest,
    SampleOut,
)
from backend.app.services.merger_service import pair_after_document_change
from backend.app.services.files import (
    MIN_FREE_DISK_BYTES,
    UploadRejected,
    content_hash,
    pdf_page_count,
    save_pdf_upload,
    store_pdf,
)
from backend.app.services.pages import default_selected_pages, extract_page_metadata
from backend.app.services.job_queue import enqueue
from backend.app.services.sample_identity import free_sample_name, names_in_use, rekey_after_move
from pipeline.manual_input import (
    ADVANCED_GROUPS as TEMPLATE_ADVANCED_GROUPS,
    FIELDS as TEMPLATE_FIELDS,
    TemplateError,
    read_template,
    rename_samples,
    write_template,
)


router = APIRouter(prefix="/api/documents", tags=["documents"])


def _safe_pdf_filename(name: str) -> str:
    fallback = "document.pdf"
    cleaned = Path(name or fallback).name.replace('"', "").strip() or fallback
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned


def _document_out(
    document: dict,
    latest_job: dict | None = None,
    duplicate_of: str | None = None,
) -> DocumentOut:
    payload = {key: value for key, value in document.items() if key != "stored_path"}
    payload["latest_job"] = JobOut(**latest_job) if latest_job else None
    payload["duplicate_of"] = duplicate_of
    return DocumentOut(**payload)


def _fields_set(payload) -> set[str]:
    return set(
        getattr(payload, "model_fields_set", getattr(payload, "__fields_set__", set()))
    )


def _normalize_pages(pages: list[int] | None) -> list[int]:
    if pages is None:
        return []
    normalized: list[int] = []
    for page in pages:
        try:
            value = int(page)
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in normalized:
            normalized.append(value)
    return sorted(normalized)


def _validate_project(
    conn,
    *,
    owner_id: str,
    project_id: str | None,
    current_user: AuthContext,
) -> str | None:
    if not project_id:
        return None
    project = get_project_for_user(
        conn,
        user_id=owner_id,
        project_id=project_id,
        is_admin=False,
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project niet gevonden.")
    return project_id


def _load_or_generate_pages(conn, document: dict) -> list[dict]:
    if _is_template(document):
        return []
    pages = list_document_pages(conn, document["id"])
    if pages:
        return pages
    pdf_path = Path(document["stored_path"]).expanduser()
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail="PDF bestand niet gevonden.")
    pages = extract_page_metadata(str(pdf_path))
    return replace_document_pages(conn, document_id=document["id"], pages=pages)


def _pages_out(document: dict, pages: list[dict]) -> list[DocumentPageOut]:
    selected = set(_normalize_pages(document.get("selected_pages") or []))
    return [
        DocumentPageOut(**{**page, "is_selected": int(page["page_number"]) in selected})
        for page in pages
    ]


def _rekey_and_pair_after_move(conn, *, owner_id: str, previous_projects: dict[str, str | None]) -> None:
    """After documents moved project: re-key their samples (and those of
    documents that shared them), then pair every project involved."""
    changed = rekey_after_move(conn, user_id=owner_id, document_ids=list(previous_projects))
    document_ids = list(dict.fromkeys([*previous_projects, *changed]))
    current = conn.execute(
        "SELECT project_id FROM documents WHERE user_id = %s AND id = ANY(%s::text[])",
        (owner_id, document_ids),
    ).fetchall()
    pair_after_document_change(
        conn, user_id=owner_id, document_ids=document_ids,
        project_ids=[*previous_projects.values(), *(row["project_id"] for row in current)],
    )


def _list_accessible_documents(conn, current_user: AuthContext) -> list[dict]:
    owner_id = current_user.acting_user_id or current_user.user_id
    if current_user.is_admin and current_user.acting_user_id:
        return list_documents(conn, current_user.acting_user_id)
    if current_user.is_admin:
        return list_all_documents(conn)
    return list_documents(conn, owner_id)


@router.get("", response_model=list[DocumentOut])
def list_user_documents(current_user: AuthContext = Depends(get_current_user)) -> list[DocumentOut]:
    with get_conn() as conn:
        documents = _list_accessible_documents(conn, current_user)
        return [
            _document_out(
                doc,
                get_latest_job_for_document(conn, doc["user_id"], doc["id"]),
            )
            for doc in documents
        ]


def _get_accessible_document(
    conn,
    document_id: str,
    current_user: AuthContext,
) -> dict | None:
    if current_user.is_admin:
        return get_document_by_id(conn, document_id)
    return get_document(conn, current_user.user_id, document_id)


# The largest real lab report seen so far is ~128 MB; nginx allows 200 MB.
MAX_UPLOAD_BYTES = 150 * 1024 * 1024
# Every page is read when a document is first opened and when it is processed,
# so a huge page count ties up the server. The longest real report so far has
# 1,506 pages (about 240 MB and 40 s to process).
MAX_UPLOAD_PAGES = 2500
MAX_TEMPLATE_BYTES = 5 * 1024 * 1024
STORAGE_QUOTA_REACHED = (
    "Je account gebruikt al {used} MB van de {quota} MB opslag. "
    "Verwijder oude documenten of neem contact op met de beheerder."
)
SERVER_STORAGE_FULL = "De server heeft te weinig opslagruimte. Neem contact op met de beheerder."
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TEMPLATE_DOWNLOAD_NAME = "CBO-monsterwaarden-template.xlsx"
# Reports only pair within a project, so nothing is processed without one.
PROJECT_REQUIRED = "Kies eerst een project voor dit document."


def _is_template(document: dict) -> bool:
    return document.get("source_type") == "template"


def _clean_title(title: str | None) -> str:
    clean_title = (title or "").strip()
    if not clean_title:
        raise HTTPException(status_code=400, detail="Documentnaam is verplicht.")
    if len(clean_title) > 180:
        raise HTTPException(status_code=400, detail="Documentnaam mag maximaal 180 tekens zijn.")
    return clean_title


def _xlsx_name(title: str) -> str:
    stem = Path(title).name.replace('"', "").strip() or "monsterwaarden"
    return stem if stem.lower().endswith(".xlsx") else f"{stem}.xlsx"


def _create_template_document(
    *,
    current_user: AuthContext,
    title: str,
    project_id: str | None,
    content: bytes,
    original_name: str,
    name_choices: dict[str, str] | None = None,
) -> DocumentOut:
    """Store a filled-in template as a document and start processing it.

    The workbook is validated here so the user sees every problem at once,
    instead of a failed job; the worker reads it again with the same function.
    A sample name already used in the project needs the user's choice first
    (409 with the names and proposed new names; nothing is stored).
    """
    owner_id = current_user.acting_user_id or current_user.user_id
    try:
        names = list(dict.fromkeys(read_template(content)["sample_id"]))
    except TemplateError as exc:
        raise HTTPException(status_code=400, detail=" ".join(exc.problems)) from exc

    digest = content_hash(content)
    settings = get_settings()
    with get_conn(settings) as conn:
        clean_project_id = _validate_project(
            conn,
            owner_id=owner_id,
            project_id=(project_id or "").strip() or None,
            current_user=current_user,
        )
        # As for a PDF: hand-entered samples belong to a project too.
        if not clean_project_id:
            raise HTTPException(status_code=400, detail=PROJECT_REQUIRED)
        existing = get_document_by_hash(conn, owner_id, digest)
        if existing:
            latest_job = get_latest_job_for_document(conn, owner_id, existing["id"])
            return _document_out(existing, latest_job, duplicate_of=existing["id"])

        renames = _resolve_name_clashes(
            conn, owner_id=owner_id, project_id=clean_project_id, names=names, choices=name_choices or {},
        )
        if renames:
            # Written into the stored workbook, so a reprocess keeps the names.
            content = rename_samples(content, renames)
        # Small files, but without this an account could post them until the disk is full.
        refusal = _storage_refusal(
            conn, settings, owner_id=owner_id, size=len(content), is_admin=current_user.is_admin,
        )
        if refusal:
            raise refusal
        stored = store_pdf(settings.upload_dir, owner_id, original_name, content)
        document = create_document(
            conn,
            document_id=stored["id"],
            user_id=owner_id,
            original_name=original_name,
            title=title,
            stored_path=stored["stored_path"],
            content_hash=digest,
            file_size=len(content),
            project_id=clean_project_id,
            source_type="template",
        )
        log_user_activity(
            conn,
            user_id=owner_id,
            event_type="upload",
            metadata={
                "document_id": document["id"],
                "original_name": document["original_name"],
                "source_type": "template",
                **activity_actor_metadata(current_user, owner_id),
            },
        )
        # No Gemini call and no page parsing, so no daily quota.
        job = create_job(conn, job_id=uuid.uuid4().hex, document_id=document["id"], user_id=owner_id)
    enqueue(job["id"], owner_id, document["id"])
    out = _document_out(document, job)
    out.renamed_samples = renames
    return out


def _resolve_name_clashes(conn, *, owner_id: str, project_id: str | None, names: list[str], choices: dict) -> dict:
    """{entered name: new name} for the clashing names the user chose to keep
    apart; 409 listing every clash while any is undecided."""
    clashing = sorted(names_in_use(conn, user_id=owner_id, project_id=project_id, names=names))
    if not clashing:
        return {}
    taken = set(names)
    proposals = {}
    for name in clashing:
        proposals[name] = free_sample_name(conn, user_id=owner_id, project_id=project_id, name=name, taken=taken)
        taken.add(proposals[name])
    if any(choices.get(name) not in ("new", "combine") for name in clashing):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "name_clash",
                "message": "Een of meer monsternamen bestaan al in dit project.",
                "clashes": [{"name": name, "suggestion": proposals[name]} for name in clashing],
            },
        )
    return {name: proposals[name] for name in clashing if choices[name] == "new"}


@router.get("/template")
def download_template(user_id: str = Depends(get_user_id)) -> Response:
    return Response(
        content=write_template(),
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{TEMPLATE_DOWNLOAD_NAME}"'},
    )


@router.get("/template/fields")
def list_template_fields(user_id: str = Depends(get_user_id)) -> list[dict]:
    """The template's rows, in order, for the manual-entry form."""
    return [
        {
            "key": field.key,
            "label": field.label.strip(),
            "unit": field.unit_label,
            "group": field.group,
            "advanced": field.group in TEMPLATE_ADVANCED_GROUPS,
        }
        for field in TEMPLATE_FIELDS
    ]


@router.post("/template", response_model=DocumentOut)
async def upload_template(
    file: UploadFile = File(...),
    title: str = Form(...),
    project_id: str | None = Form(default=None),
    name_choices: str | None = Form(default=None),
    current_user: AuthContext = Depends(get_current_user),
) -> DocumentOut:
    clean_title = _clean_title(title)
    try:
        choices = json.loads(name_choices) if name_choices else {}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ongeldige keuze voor de monsternamen.") from exc
    content = await file.read(MAX_TEMPLATE_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Het bestand is leeg.")
    if len(content) > MAX_TEMPLATE_BYTES:
        raise HTTPException(status_code=413, detail="Een ingevulde template is hooguit 5 MB.")
    return _create_template_document(
        current_user=current_user,
        title=clean_title,
        project_id=project_id,
        content=content,
        original_name=_xlsx_name(file.filename or clean_title),
        name_choices=choices if isinstance(choices, dict) else {},
    )


@router.post("/manual", response_model=DocumentOut)
def create_manual_entry(
    payload: ManualEntryIn,
    current_user: AuthContext = Depends(get_current_user),
) -> DocumentOut:
    clean_title = _clean_title(payload.title)
    samples: dict[str, dict[str, object]] = {}
    for sample in payload.samples:
        name = sample.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Elk monster heeft een naam nodig.")
        if name in samples:
            raise HTTPException(status_code=400, detail=f"Monsternaam '{name}' staat er twee keer in.")
        samples[name] = {key: value for key, value in sample.values.items() if str(value).strip() != ""}
    try:
        content = write_template(samples)
    except TemplateError as exc:
        raise HTTPException(status_code=400, detail=" ".join(exc.problems)) from exc
    return _create_template_document(
        current_user=current_user,
        title=clean_title,
        project_id=payload.project_id,
        content=content,
        original_name=_xlsx_name(clean_title),
        name_choices=payload.name_choices,
    )

def _storage_refusal(conn, settings, *, owner_id: str, size: int, is_admin: bool) -> HTTPException | None:
    """The error for a new file of `size` bytes that the account's storage quota
    or the server's free disk cannot take, or None when it fits."""
    quota = settings.storage_quota_bytes
    if quota and not is_admin:
        used = stored_bytes_for_user(conn, owner_id)
        if used + size > quota:
            return HTTPException(status_code=413, detail=STORAGE_QUOTA_REACHED.format(
                used=used // (1024 * 1024), quota=quota // (1024 * 1024),
            ))
    if shutil.disk_usage(settings.upload_dir).free < MIN_FREE_DISK_BYTES:
        return HTTPException(status_code=507, detail=SERVER_STORAGE_FULL)
    return None


def _refuse_stored(stored: dict, status_code: int, detail: str) -> HTTPException:
    """Delete a file that was written before it was refused, and the error to raise."""
    Path(stored["stored_path"]).unlink(missing_ok=True)
    return HTTPException(status_code=status_code, detail=detail)


@router.post("", response_model=DocumentOut)
async def upload_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    current_user: AuthContext = Depends(get_current_user),
) -> DocumentOut:
    user_id = current_user.acting_user_id or current_user.user_id
    if file.content_type not in {"application/pdf", "application/octet-stream"}:
        raise HTTPException(status_code=400, detail="Alleen PDF uploads worden ondersteund.")

    clean_title = _clean_title(title)

    settings = get_settings()
    try:
        stored = await save_pdf_upload(settings.upload_dir, user_id, file, max_bytes=MAX_UPLOAD_BYTES)
    except UploadRejected as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    with get_conn(settings) as conn:
        existing = get_document_by_hash(conn, user_id, stored["content_hash"])
        if existing:
            # The existing document keeps its own title; the upload page shows
            # it as already uploaded. The copy just written is not needed.
            Path(stored["stored_path"]).unlink(missing_ok=True)
            latest_job = get_latest_job_for_document(conn, user_id, existing["id"])
            return _document_out(existing, latest_job, duplicate_of=existing["id"])

        page_count = pdf_page_count(Path(stored["stored_path"]))
        if page_count is not None and page_count > MAX_UPLOAD_PAGES:
            raise _refuse_stored(
                stored, 413, f"Het bestand heeft {page_count} pagina's; het maximum is {MAX_UPLOAD_PAGES}."
            )

        refusal = _storage_refusal(
            conn, settings, owner_id=user_id, size=stored["file_size"], is_admin=current_user.is_admin,
        )
        if refusal:
            raise _refuse_stored(stored, refusal.status_code, refusal.detail)

        document = create_document(
            conn,
            document_id=stored["id"],
            user_id=user_id,
            original_name=file.filename or stored["stored_name"],
            title=clean_title,
            stored_path=stored["stored_path"],
            content_hash=stored["content_hash"],
            file_size=stored["file_size"],
        )
        log_user_activity(
            conn,
            user_id=user_id,
            event_type="upload",
            metadata={"document_id": document["id"], "original_name": document["original_name"]},
        )
        return _document_out(document)


@router.get("/{document_id}", response_model=DocumentOut)
def get_user_document(
    document_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> DocumentOut:
    with get_conn() as conn:
        document = _get_accessible_document(conn, document_id, current_user)
        if not document:
            raise HTTPException(status_code=404, detail="Document niet gevonden.")
        return _document_out(
            document,
            get_latest_job_for_document(conn, document["user_id"], document_id),
        )


@router.patch("/projects", response_model=list[DocumentOut])
def update_user_documents_project(
    payload: DocumentsProjectUpdate,
    current_user: AuthContext = Depends(get_current_user),
) -> list[DocumentOut]:
    document_ids = []
    seen_ids = set()
    for document_id in payload.document_ids:
        value = str(document_id or "").strip()
        if not value or value in seen_ids:
            continue
        seen_ids.add(value)
        document_ids.append(value)

    if not document_ids:
        raise HTTPException(status_code=400, detail="Selecteer minimaal een document.")

    requested_project_id = (payload.project_id or "").strip() or None

    with get_conn() as conn:
        moved: dict[str, list[str]] = {}   # owner -> documents whose project changed
        previous_projects: dict[str, str | None] = {}
        for document_id in document_ids:
            document = _get_accessible_document(conn, document_id, current_user)
            if not document:
                raise HTTPException(status_code=404, detail="Document niet gevonden.")

            project_id = _validate_project(
                conn,
                owner_id=document["user_id"],
                project_id=requested_project_id,
                current_user=current_user,
            )
            update_document_settings(
                conn,
                document_id=document_id,
                project_id_provided=True,
                project_id=project_id,
            )
            if (document.get("project_id") or None) != project_id:
                moved.setdefault(document["user_id"], []).append(document_id)
                previous_projects[document_id] = document.get("project_id")
        # A sample is one name within one project: a moved document's samples
        # leave the old project's samples (sample_identity).
        for owner_id, moved_ids in moved.items():
            _rekey_and_pair_after_move(conn, owner_id=owner_id, previous_projects={
                document_id: previous_projects[document_id] for document_id in moved_ids
            })

        documents = _list_accessible_documents(conn, current_user)
        return [
            _document_out(doc, get_latest_job_for_document(conn, doc["user_id"], doc["id"]))
            for doc in documents
        ]


@router.patch("/{document_id}", response_model=DocumentOut)
def update_user_document(
    document_id: str,
    payload: DocumentUpdate,
    current_user: AuthContext = Depends(get_current_user),
) -> DocumentOut:
    fields = _fields_set(payload)
    with get_conn() as conn:
        document = _get_accessible_document(conn, document_id, current_user)
        if not document:
            raise HTTPException(status_code=404, detail="Document niet gevonden.")

        title = None
        if "title" in fields:
            title = (payload.title or "").strip()
            if not title:
                raise HTTPException(status_code=400, detail="Documentnaam is verplicht.")

        project_id = None
        if "project_id" in fields:
            project_id = _validate_project(
                conn,
                owner_id=document["user_id"],
                project_id=(payload.project_id or "").strip() or None,
                current_user=current_user,
            )

        updated = update_document_settings(
            conn,
            document_id=document_id,
            title_provided="title" in fields,
            title=title,
            project_id_provided="project_id" in fields,
            project_id=project_id,
            selected_pages_provided="selected_pages" in fields,
            selected_pages=_normalize_pages(payload.selected_pages),
        )
        if "project_id" in fields and (document.get("project_id") or None) != project_id:
            _rekey_and_pair_after_move(conn, owner_id=document["user_id"],
                                       previous_projects={document_id: document.get("project_id")})
        return _document_out(
            updated or document,
            get_latest_job_for_document(conn, document["user_id"], document_id),
        )


@router.get("/{document_id}/pages", response_model=list[DocumentPageOut])
def get_document_pages(
    document_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> list[DocumentPageOut]:
    with get_conn() as conn:
        document = _get_accessible_document(conn, document_id, current_user)
        if not document:
            raise HTTPException(status_code=404, detail="Document niet gevonden.")
        pages = _load_or_generate_pages(conn, document)
        if not _normalize_pages(document.get("selected_pages") or []):
            selected_pages = default_selected_pages(pages)
            document = update_document_settings(
                conn,
                document_id=document_id,
                selected_pages_provided=True,
                selected_pages=selected_pages,
            ) or document
        return _pages_out(document, pages)


@router.get("/{document_id}/samples", response_model=list[SampleOut])
def get_document_samples(
    document_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> list[SampleOut]:
    with get_conn() as conn:
        document = _get_accessible_document(conn, document_id, current_user)
        if not document:
            raise HTTPException(status_code=404, detail="Document niet gevonden.")
        return [
            SampleOut(**sample)
            for sample in list_document_samples(
                conn,
                user_id=document["user_id"],
                document_id=document_id,
            )
        ]


@router.delete("/{document_id}", status_code=204)
def delete_user_document(
    document_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> Response:
    with get_conn() as conn:
        document = _get_accessible_document(conn, document_id, current_user)
        if not document:
            raise HTTPException(status_code=404, detail="Document niet gevonden.")

        stored_path = document.get("stored_path")
        doc_sample_ids = [
            r["sample_id"]
            for r in conn.execute(
                "SELECT sample_id FROM sample_sources WHERE user_id = %s AND document_id = %s",
                (document["user_id"], document_id),
            ).fetchall()
        ]
        delete_document(conn, document_id)
        # Merges built from the document go; its project's other reports pair
        # again without it.
        pair_after_document_change(conn, user_id=document["user_id"], document_ids=[document_id],
                                   project_ids=[document.get("project_id")])
        sweep_orphan_samples(
            conn, user_id=document["user_id"], sample_ids=doc_sample_ids,
        )

    if stored_path:
        pdf_path = Path(stored_path).expanduser()
        try:
            if pdf_path.is_file():
                pdf_path.unlink()
        except OSError:
            # The database delete is the source of truth; a missing filesystem cleanup
            # should not keep the archived record alive.
            pass

    return Response(status_code=204)


@router.get("/{document_id}/file")
def get_document_file(
    document_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> FileResponse:
    with get_conn() as conn:
        document = _get_accessible_document(conn, document_id, current_user)
        if not document:
            raise HTTPException(status_code=404, detail="Document niet gevonden.")

    pdf_path = Path(document["stored_path"]).expanduser()
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail="PDF bestand niet gevonden.")

    if _is_template(document):
        filename = _xlsx_name(document.get("original_name") or document.get("title") or "")
        media_type, disposition = XLSX_MEDIA_TYPE, "attachment"
    else:
        filename = _safe_pdf_filename(document.get("original_name") or document.get("title") or "")
        media_type, disposition = "application/pdf", "inline"
    encoded_name = quote(filename)
    return FileResponse(
        str(pdf_path),
        media_type=media_type,
        filename=filename,
        headers={
            "Content-Disposition": (
                f"{disposition}; filename=\"{filename}\"; filename*=UTF-8''{encoded_name}"
            )
        },
    )


DAILY_QUOTA_REACHED = (
    "Je hebt het maximale aantal verwerkingen voor vandaag bereikt. Probeer het morgen opnieuw."
)


@router.post("/{document_id}/process", response_model=JobOut)
def process_document(
    document_id: str,
    payload: ProcessDocumentRequest | None = Body(default=None),
    current_user: AuthContext = Depends(get_current_user),
) -> JobOut:
    with get_conn() as conn:
        document = _get_accessible_document(conn, document_id, current_user)
        if not document:
            raise HTTPException(status_code=404, detail="Document niet gevonden.")
        owner_id = document["user_id"]
        fields = _fields_set(payload) if payload else set()

        # A document already waiting or being processed keeps that job: a
        # second click must not process it twice at the same time.
        current_job = get_latest_job_for_document(conn, owner_id, document_id)
        if current_job and current_job["status"] in ("queued", "running"):
            return JobOut(**current_job)

        project_id = None
        if payload and "project_id" in fields:
            project_id = _validate_project(
                conn,
                owner_id=owner_id,
                project_id=(payload.project_id or "").strip() or None,
                current_user=current_user,
            )

        # Reports only pair within a project, so a PDF is not processed
        # without one.
        final_project_id = project_id if payload and "project_id" in fields else document.get("project_id")
        if not final_project_id and not _is_template(document):
            raise HTTPException(status_code=400, detail=PROJECT_REQUIRED)

        selected_pages = (
            _normalize_pages(payload.selected_pages)
            if payload and "selected_pages" in fields
            else _normalize_pages(document.get("selected_pages") or [])
        )
        if not selected_pages and not _is_template(document):
            pages = _load_or_generate_pages(conn, document)
            selected_pages = default_selected_pages(pages)

        previous_project_id = document.get("project_id") or None
        document = update_document_settings(
            conn,
            document_id=document_id,
            project_id_provided=payload is not None and "project_id" in fields,
            project_id=project_id,
            selected_pages_provided=True,
            selected_pages=selected_pages,
        ) or document
        if previous_project_id and previous_project_id != (document.get("project_id") or None):
            # The job pairs the new project; the old one pairs without it now.
            pair_after_document_change(conn, user_id=owner_id, document_ids=[document_id],
                                       project_ids=[previous_project_id])

        # A cap per account per day against runaway use of the queue. Gemini
        # cost is capped separately (CBC_AI_DAILY_CALL_BUDGET): extraction makes
        # no AI calls.
        quota = get_settings().daily_process_quota
        if (
            quota > 0
            and not _is_template(document)
            and not current_user.is_admin
            and count_recent_processing_jobs(conn, user_id=owner_id) >= quota
        ):
            raise HTTPException(status_code=429, detail=DAILY_QUOTA_REACHED)

        job = create_job(
            conn,
            job_id=uuid.uuid4().hex,
            document_id=document_id,
            user_id=owner_id,
        )

    enqueue(job["id"], owner_id, document_id)
    log_reprocess_activity_safely(
        user_id=owner_id,
        document_id=document_id,
        metadata={
            "job_id": job["id"],
            "original_name": document.get("original_name"),
            **activity_actor_metadata(current_user, owner_id),
        },
    )
    return JobOut(**job)
