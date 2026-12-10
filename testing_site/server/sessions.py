"""Sessions, uploads and run results, stored as JSON under testing_site/data/.

    data/uploads/<sha256>.pdf
    data/sessions/<session_id>/session.json
    data/sessions/<session_id>/runs/<run_id>/summary.json   small; scanned for history
    data/sessions/<session_id>/runs/<run_id>/result.json    everything the run recorded
"""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from testing_site.server import paths

_LOCK = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(path)


def _read(path: Path):
    return json.loads(path.read_text())


def _session_dir(session_id: str) -> Path:
    if not session_id or "/" in session_id or ".." in session_id:
        raise KeyError(session_id)
    return paths.SESSION_DIR / session_id


# ── Uploads ─────────────────────────────────────────────────────────────────

def store_upload(content: bytes) -> str:
    sha = hashlib.sha256(content).hexdigest()
    target = pdf_path(sha)
    if not target.exists():
        target.write_bytes(content)
    return sha


def pdf_path(sha: str) -> Path:
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        raise KeyError(sha)
    return paths.UPLOAD_DIR / f"{sha}.pdf"


def document_id(sha: str) -> str:
    """Stands in for the backend's document uuid. Merge grouping orders by it."""
    return f"doc_{sha[:12]}"


# ── Sessions ────────────────────────────────────────────────────────────────

def create_session(name: str) -> dict:
    session = {
        "id": uuid.uuid4().hex[:12],
        "name": name.strip() or "Untitled session",
        "created": now(),
        "documents": [],
    }
    _write(_session_dir(session["id"]) / "session.json", session)
    return session


def get_session(session_id: str) -> dict:
    path = _session_dir(session_id) / "session.json"
    if not path.exists():
        raise KeyError(session_id)
    return _read(path)


def save_session(session: dict) -> None:
    _write(_session_dir(session["id"]) / "session.json", session)


def list_sessions() -> list[dict]:
    out = []
    for path in sorted(paths.SESSION_DIR.glob("*/session.json")):
        try:
            session = _read(path)
        except Exception:
            continue
        runs = list_runs(session["id"])
        session["run_count"] = len(runs)
        session["last_run"] = runs[0] if runs else None
        out.append(session)
    return sorted(out, key=lambda s: s["created"], reverse=True)


def delete_session(session_id: str) -> None:
    shutil.rmtree(_session_dir(session_id), ignore_errors=True)


def add_document(session_id: str, sha: str, filename: str, size: int) -> dict:
    with _LOCK:
        session = get_session(session_id)
        if not any(d["sha256"] == sha for d in session["documents"]):
            session["documents"].append({
                "sha256": sha, "document_id": document_id(sha),
                "filename": filename, "size": size, "added": now(),
            })
            save_session(session)
        return session


def remove_document(session_id: str, sha: str) -> dict:
    with _LOCK:
        session = get_session(session_id)
        session["documents"] = [d for d in session["documents"] if d["sha256"] != sha]
        save_session(session)
        return session


# ── Runs ────────────────────────────────────────────────────────────────────

def _run_dir(session_id: str, run_id: str) -> Path:
    if not run_id or "/" in run_id or ".." in run_id:
        raise KeyError(run_id)
    return _session_dir(session_id) / "runs" / run_id


def start_run(session: dict, use_llm: bool) -> dict:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:6]
    summary = {
        "run_id": run_id,
        "session_id": session["id"],
        "started": now(),
        "finished": None,
        "status": "running",
        "progress": "queued",
        "error": None,
        "use_llm": use_llm,
        "documents": [
            {"sha256": d["sha256"], "document_id": d["document_id"], "filename": d["filename"]}
            for d in session["documents"]
        ],
    }
    save_summary(summary)
    return summary


def save_summary(summary: dict) -> None:
    _write(_run_dir(summary["session_id"], summary["run_id"]) / "summary.json", summary)


def save_result(summary: dict, result: dict) -> None:
    _write(_run_dir(summary["session_id"], summary["run_id"]) / "result.json", result)


def get_summary(session_id: str, run_id: str) -> dict:
    path = _run_dir(session_id, run_id) / "summary.json"
    if not path.exists():
        raise KeyError(run_id)
    return _read(path)


def get_result(session_id: str, run_id: str) -> dict:
    path = _run_dir(session_id, run_id) / "result.json"
    if not path.exists():
        raise KeyError(run_id)
    return _read(path)


def list_runs(session_id: str) -> list[dict]:
    runs = []
    for path in (_session_dir(session_id) / "runs").glob("*/summary.json"):
        try:
            runs.append(_read(path))
        except Exception:
            continue
    return sorted(runs, key=lambda r: r["run_id"], reverse=True)


def mark_interrupted_runs() -> None:
    """A run still 'running' at startup died with the previous server."""
    for path in paths.SESSION_DIR.glob("*/runs/*/summary.json"):
        try:
            summary = _read(path)
        except Exception:
            continue
        if summary.get("status") == "running":
            summary.update(status="failed", error="Server stopped during the run", finished=now())
            _write(path, summary)


def previous_run_with_pdf(sha: str, before_run_id: str) -> dict | None:
    """The most recent completed run, in any session, that included this PDF."""
    best = None
    for path in paths.SESSION_DIR.glob("*/runs/*/summary.json"):
        try:
            summary = _read(path)
        except Exception:
            continue
        if summary.get("status") != "completed" or summary["run_id"] >= before_run_id:
            continue
        if not any(d["sha256"] == sha for d in summary.get("documents", [])):
            continue
        if best is None or summary["run_id"] > best["run_id"]:
            best = summary
    return best
