"""Hand-entered values through the API: the manual-entry form and the Excel
template become a 'template' document that is processed, scored and
reprocessed like a PDF .

Calls the routes in backend/app/api/routes/documents.py with the worker run
synchronously. Needs a throwaway Postgres, never a real database: it truncates
every table it touches. Uploaded files go to a temporary directory.

    CBC_DATABASE_URL='postgresql://postgres:test@127.0.0.1:55432/cbctest?sslmode=disable' \
        .venv/bin/python -m pipeline.tests.test_manual_entry_api
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_UPLOADS = tempfile.TemporaryDirectory()
os.environ["CBC_UPLOAD_DIR"] = _UPLOADS.name

from fastapi import HTTPException, UploadFile  # noqa: E402

from backend.app.api.deps import AuthContext  # noqa: E402
from backend.app.api.routes import analysis, documents  # noqa: E402
from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import get_conn, init_database, load_sample_scores  # noqa: E402
from backend.app.models import AnalysisRequest, ManualEntryIn, ManualSampleIn  # noqa: E402
from backend.app.services.pipeline import process_document_job  # noqa: E402
from pipeline.manual_input import read_template, write_template  # noqa: E402
from pipeline.tests.test_reprocess_preserves_edits import USER, _guard, _reset  # noqa: E402

ME = AuthContext(user_id=USER)
LUTUM, SILT, ZAND_DS, KALK = (
    "Lutum (fractie < 2um)", "Silt (2um < fractie < 63um)", "Zandgehalte (% ds)", "Kalk (CaCO3)",
)


def _run_inline(job_id: str, owner_id: str, document_id: str) -> None:
    with contextlib.redirect_stdout(io.StringIO()):
        process_document_job(job_id, owner_id, document_id)


PROJECT = "proj-manual"


def _refused(call) -> str:
    try:
        call()
    except HTTPException as exc:
        return f"{exc.status_code} {exc.detail}"
    return ""


def _upload(content: bytes, title: str):
    upload = UploadFile(file=io.BytesIO(content), filename="ingevuld.xlsx")
    return asyncio.run(documents.upload_template(file=upload, title=title, project_id=PROJECT, name_choices=None,
                                                 current_user=ME))


def _sample_id(conn, document_id: str, name: str) -> str:
    return conn.execute(
        "SELECT s.id FROM samples s JOIN sample_sources ss ON ss.sample_id = s.id AND ss.user_id = s.user_id "
        "WHERE ss.document_id = %s AND s.display_name = %s",
        (document_id, name),
    ).fetchone()["id"]


def main() -> int:
    settings = get_settings()
    _guard(settings)
    init_database(settings=settings)
    documents.enqueue = _run_inline

    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    with get_conn(settings) as conn:
        _reset(conn)
        conn.execute(
            "INSERT INTO projects (id, name, company_id, owner_user_id, created_by, created_at, updated_at) "
            "VALUES (%s, %s, NULL, %s, %s, now(), now()) ON CONFLICT DO NOTHING",
            (PROJECT, PROJECT, USER, USER),
        )
        conn.commit()

    check(_refused(lambda: documents.create_manual_entry(
        ManualEntryIn(title="Zonder project", samples=[ManualSampleIn(name="X1", values={"ph": 7})]), current_user=ME,
    )).startswith("400 Kies eerst een project"), "an entry without a project is refused")

    entry = ManualEntryIn(title="Handmatig MV01", project_id=PROJECT, samples=[
        ManualSampleIn(name="MV01", values={"lutum": 10, "silt": "25", "zand": 65,
                                            "organische_stof": "5", "kalk": 3, "grof": 1, "ph": "7,1"}),
        ManualSampleIn(name="MV02", values={"lutum": 8, "ph": "", "organische_stof": "<0,5"}),
    ])
    document = documents.create_manual_entry(entry, current_user=ME)
    check(document.source_type == "template" and document.original_name == "Handmatig MV01.xlsx",
          f"the form becomes a template document ({document.source_type}, {document.original_name})")

    with get_conn(settings) as conn:
        status = conn.execute("SELECT status FROM documents WHERE id = %s", (document.id,)).fetchone()["status"]
        mv01 = _sample_id(conn, document.id, "MV01")
        scores = load_sample_scores(conn, USER, mv01)
    check(status == "processed", f"the document is processed (status {status})")
    check(scores[LUTUM] == 10 and scores[SILT] == 25 and scores["pH-waarde"] == 7.1,
          f"entered values are scored ({scores[LUTUM]}, {scores[SILT]}, {scores['pH-waarde']})")
    check(abs(scores[ZAND_DS] - 65 * (1 - 0.05 - 0.03 - 0.01)) < 1e-6,
          f"the dry-solids sand is derived from the entered fractions ({scores[ZAND_DS]})")

    with contextlib.redirect_stdout(io.StringIO()):
        result = analysis.run_analysis(AnalysisRequest(sample_ids=[mv01]), user_id=USER)
    check(result.samples[0].grain_size.complete and result.samples[0].scores,
          "/api/analysis scores the sample and finds its grain size complete")

    fields = documents.list_template_fields(user_id=USER)
    check(fields[0]["key"] == "lutum" and all(set(f) == {"key", "label", "unit", "group", "advanced"} for f in fields),
          "the form's field list comes from the template")
    check(documents.get_document_pages(document.id, current_user=ME) == [],
          "a template document has no pages")
    response = documents.get_document_file(document.id, current_user=ME)
    check(response.media_type.endswith("spreadsheetml.sheet"), "its file is served as the workbook")

    with contextlib.redirect_stdout(io.StringIO()):
        job = documents.process_document(document.id, payload=None, current_user=ME)
    with get_conn(settings) as conn:
        again = load_sample_scores(conn, USER, mv01)
    check(job.status in {"queued", "pending", "running", "completed"} and again[LUTUM] == 10,
          f"it can be reprocessed (job {job.status}, lutum {again[LUTUM]})")

    # A name already used in the project needs the user's choice.
    again_entry = ManualEntryIn(title="Nog een MV01", project_id=PROJECT, samples=[ManualSampleIn(name="MV01", values={"ph": 6.5})])
    try:
        documents.create_manual_entry(again_entry, current_user=ME)
        clash = None
    except HTTPException as exc:
        clash = exc
    check(clash is not None and clash.status_code == 409
          and clash.detail["clashes"] == [{"name": "MV01", "suggestion": "MV01 (2)"}],
          f"a name already in use is refused with a proposed new name ({getattr(clash, 'detail', None)})")
    kept_apart = documents.create_manual_entry(
        again_entry.model_copy(update={"name_choices": {"MV01": "new"}}), current_user=ME)
    with get_conn(settings) as conn:
        apart_id = _sample_id(conn, kept_apart.id, "MV01 (2)")
        apart = load_sample_scores(conn, USER, apart_id)
        original = load_sample_scores(conn, USER, mv01)
    check(kept_apart.renamed_samples == {"MV01": "MV01 (2)"} and apart["pH-waarde"] == 6.5
          and original["pH-waarde"] == 7.1,
          "choosing 'new' stores it as 'MV01 (2)' and leaves MV01 alone")
    combined = documents.create_manual_entry(
        ManualEntryIn(title="Aanvulling MV01", project_id=PROJECT, samples=[ManualSampleIn(name="MV01", values={"cec": 150})],
                      name_choices={"MV01": "combine"}),
        current_user=ME)
    with get_conn(settings) as conn:
        merged_scores = load_sample_scores(conn, USER, mv01)
    check(not combined.renamed_samples and merged_scores["CEC"] == 150 and merged_scores[LUTUM] == 10,
          "choosing 'combine' adds the values to the existing MV01")
    third = documents.create_manual_entry(
        ManualEntryIn(title="Derde MV01", project_id=PROJECT, samples=[ManualSampleIn(name="MV01", values={"ph": 6})],
                      name_choices={"MV01": "new"}),
        current_user=ME)
    check(third.renamed_samples == {"MV01": "MV01 (3)"}, f"the next free name is used ({third.renamed_samples})")

    clash_file = write_template({"MV01": {"ph": 5.5}})
    check("409" in _refused(lambda: _upload(clash_file, "Template met MV01")),
          "an uploaded template with a used name also asks first")
    upload = UploadFile(file=io.BytesIO(clash_file), filename="mv01.xlsx")
    renamed_upload = asyncio.run(documents.upload_template(
        file=upload, title="Template met MV01", project_id=PROJECT,
        name_choices=json.dumps({"MV01": "new"}), current_user=ME))
    with get_conn(settings) as conn:
        stored_path = conn.execute("SELECT stored_path FROM documents WHERE id = %s",
                                   (renamed_upload.id,)).fetchone()["stored_path"]
    stored_names = set(read_template(Path(stored_path).read_bytes())["sample_id"])
    check(stored_names == {"MV01 (4)"}, f"the new name is written into the stored workbook ({stored_names})")

    filled = write_template({"MV03": {"lutum": 12, "silt": 30, "zand": 58, "kalk": 2}})
    uploaded = _upload(filled, "Ingevulde template")
    with get_conn(settings) as conn:
        mv03 = _sample_id(conn, uploaded.id, "MV03")
        scores = load_sample_scores(conn, USER, mv03)
    check(uploaded.source_type == "template" and scores[KALK] == 2 and scores[LUTUM] == 12,
          "an uploaded template is stored and scored")
    duplicate = _upload(filled, "Nogmaals")
    check(duplicate.duplicate_of == uploaded.id, "uploading the same workbook again returns the first")

    check("geen monsters" in _refused(lambda: _upload(write_template(), "Leeg")),
          "an empty template is refused before anything is stored")
    check("400" in _refused(lambda: documents.create_manual_entry(
        ManualEntryIn(title="x", project_id=PROJECT, samples=[ManualSampleIn(name="A", values={"lutum": 1}),
                                          ManualSampleIn(name="A ", values={"lutum": 2})]),
        current_user=ME)), "a repeated sample name is refused")
    check("Onbekende parameter" in _refused(lambda: documents.create_manual_entry(
        ManualEntryIn(title="x", project_id=PROJECT, samples=[ManualSampleIn(name="A", values={"bestaat_niet": 1})]),
        current_user=ME)), "an unknown field is refused")
    check("verplicht" in _refused(lambda: documents.create_manual_entry(
        ManualEntryIn(title=" ", project_id=PROJECT, samples=[ManualSampleIn(name="A", values={"lutum": 1})]),
        current_user=ME)), "a name for the entry is required")

    with get_conn(settings) as conn:
        _reset(conn)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
