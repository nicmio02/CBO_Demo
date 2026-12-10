"""Testing_CBO_Testing API. Local only, no auth.

    .venv/bin/python -m uvicorn testing_site.server.main:app --host 127.0.0.1 --port 8200
"""
from __future__ import annotations

import threading
import traceback

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from testing_site.server import accuracy, ground_truth, paths, report, runner, sessions

from pipeline.FeatureList import REQUIRED_COLS
from pipeline.matcher import TARGET_UNITS
from pipeline.matcher_config import ALIAS_MAP
from pipeline.orchestration import match_min_confidence

app = FastAPI(title="Testing_CBO_Testing")
sessions.mark_interrupted_runs()


def _not_found(what: str):
    return HTTPException(status_code=404, detail=f"{what} not found")


# ── Info ────────────────────────────────────────────────────────────────────

@app.get("/api/info")
def info() -> dict:
    return {
        "code_version": paths.code_version(),
        "llm_key_available": bool(paths.gemini_key()),
        "min_confidence": match_min_confidence(),
        "rules_db": str(paths.rules_db_path()),
        "run_in_progress": runner.RUN_LOCK.locked(),
    }


@app.get("/api/rules")
def rules() -> dict:
    return runner.load_rules()


@app.get("/api/canonicals")
def canonicals() -> dict:
    names = sorted(set(REQUIRED_COLS) | {v for v in ALIAS_MAP.values() if isinstance(v, str)})
    return {"scored": list(REQUIRED_COLS), "all": names, "units": TARGET_UNITS}


# ── Sessions and documents ──────────────────────────────────────────────────

class NewSession(BaseModel):
    name: str = ""


@app.get("/api/sessions")
def list_sessions() -> list[dict]:
    return sessions.list_sessions()


@app.post("/api/sessions")
def create_session(body: NewSession) -> dict:
    return sessions.create_session(body.name)


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    try:
        session = sessions.get_session(session_id)
    except KeyError:
        raise _not_found("Session")
    session["runs"] = sessions.list_runs(session_id)
    for doc in session["documents"]:
        doc["has_ground_truth"] = ground_truth.load(doc["sha256"]) is not None
    return session


@app.delete("/api/sessions/{session_id}", status_code=204)
def delete_session(session_id: str) -> None:
    sessions.delete_session(session_id)


@app.post("/api/sessions/{session_id}/documents")
async def upload_documents(session_id: str, files: list[UploadFile] = File(...)) -> dict:
    try:
        sessions.get_session(session_id)
    except KeyError:
        raise _not_found("Session")
    session = None
    for upload in files:
        content = await upload.read()
        if not content.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail=f"{upload.filename} is not a PDF")
        sha = sessions.store_upload(content)
        session = sessions.add_document(session_id, sha, upload.filename or f"{sha[:8]}.pdf", len(content))
    return session


@app.delete("/api/sessions/{session_id}/documents/{sha}")
def remove_document(session_id: str, sha: str) -> dict:
    try:
        return sessions.remove_document(session_id, sha)
    except KeyError:
        raise _not_found("Session")


@app.get("/api/pdf/{sha}")
def pdf(sha: str):
    try:
        path = sessions.pdf_path(sha)
    except KeyError:
        raise _not_found("PDF")
    if not path.exists():
        raise _not_found("PDF")
    return FileResponse(path, media_type="application/pdf",
                        headers={"Content-Disposition": "inline"})


# ── Runs ────────────────────────────────────────────────────────────────────

class RunRequest(BaseModel):
    use_llm: bool = False


def _execute(summary: dict, documents: list[dict], use_llm: bool) -> None:
    def progress(message: str) -> None:
        summary["progress"] = message
        sessions.save_summary(summary)

    try:
        result = runner.run_session(documents, use_llm=use_llm, progress=progress)
        result["run_id"] = summary["run_id"]
        result["session_id"] = summary["session_id"]
        sessions.save_result(summary, result)
        summary.update(status="completed", progress="done", finished=sessions.now(),
                       code_version=result["code_version"],
                       document_errors={d["filename"]: d["error"] for d in result["documents"] if d["error"]})
    except Exception as exc:
        traceback.print_exc()
        summary.update(status="failed", error=f"{type(exc).__name__}: {exc}", finished=sessions.now())
    sessions.save_summary(summary)


@app.post("/api/sessions/{session_id}/runs")
def start_run(session_id: str, body: RunRequest) -> dict:
    try:
        session = sessions.get_session(session_id)
    except KeyError:
        raise _not_found("Session")
    if not session["documents"]:
        raise HTTPException(status_code=400, detail="Add at least one PDF first")
    summary = sessions.start_run(session, body.use_llm)
    documents = [
        {"document_id": d["document_id"], "filename": d["filename"],
         "path": str(sessions.pdf_path(d["sha256"]))}
        for d in session["documents"]
    ]
    threading.Thread(target=_execute, args=(summary, documents, body.use_llm), daemon=True).start()
    return summary


@app.get("/api/sessions/{session_id}/runs/{run_id}/status")
def run_status(session_id: str, run_id: str) -> dict:
    try:
        return sessions.get_summary(session_id, run_id)
    except KeyError:
        raise _not_found("Run")


@app.get("/api/sessions/{session_id}/runs/{run_id}")
def run_result(session_id: str, run_id: str) -> dict:
    try:
        result = sessions.get_result(session_id, run_id)
        result["summary"] = sessions.get_summary(session_id, run_id)
    except KeyError:
        raise _not_found("Run result")
    return result


@app.get("/api/sessions/{session_id}/runs/{run_id}/accuracy")
def run_accuracy(session_id: str, run_id: str) -> dict:
    summary, result = _stored_run(session_id, run_id)
    return accuracy.compute(session_id, run_id, summary, result)


@app.get("/api/sessions/{session_id}/runs/{run_id}/report.md")
def run_report(session_id: str, run_id: str, detail: str = "summary") -> Response:
    """Everything the run found, as a Markdown file to download."""
    if detail not in ("summary", "full"):
        raise HTTPException(status_code=400, detail="detail must be summary or full")
    summary, result = _stored_run(session_id, run_id)
    session = sessions.get_session(session_id)
    text = report.build(session, summary, result, accuracy.compute(session_id, run_id, summary, result), detail)
    return Response(
        content=text, media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{report.filename(session, run_id, detail)}"'},
    )


def _stored_run(session_id: str, run_id: str) -> tuple[dict, dict]:
    try:
        return sessions.get_summary(session_id, run_id), sessions.get_result(session_id, run_id)
    except KeyError:
        raise _not_found("Run result")


# ── Ground truth ────────────────────────────────────────────────────────────

@app.get("/api/ground-truth/{sha}")
def get_ground_truth(sha: str, filename: str = "") -> dict:
    try:
        return ground_truth.load(sha) or ground_truth.empty(sha, filename)
    except KeyError:
        raise _not_found("PDF")


@app.put("/api/ground-truth/{sha}")
def put_ground_truth(sha: str, body: dict) -> dict:
    try:
        return ground_truth.save(sha, body)
    except KeyError:
        raise _not_found("PDF")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ── Built frontend (optional; `npm run dev` proxies /api instead) ──────────

_DIST = paths.SITE_ROOT / "frontend" / "dist"
if _DIST.exists():
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="frontend")
