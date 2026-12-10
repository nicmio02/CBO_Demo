"""Runs document processing jobs on a small pool of worker threads.

Every job used to start its own thread, so a busy moment parsed many large
PDFs at once, and the upload page fed a batch to the server one document at a
time, which stopped when the tab closed or one document failed. Now a job is
queued the moment it is created and the pool works through the queue in
order, CBC_PROCESSING_WORKERS at a time.

The queue lives in this process. That relies on the backend running as a
single process (one uvicorn worker, see the Dockerfile): on startup, any job
still marked running was interrupted and is failed, and every queued job is
queued again. With several processes, one would fail the others' live jobs.
"""

from __future__ import annotations

import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from backend.app.core.config import get_settings
from backend.app.core.last_error import record_error
from backend.app.database import get_conn, list_queued_jobs, mark_stale_processing_jobs
from backend.app.services.pipeline import process_document_job

# A running job that reports no progress for this long is failed. Its thread
# cannot be stopped, but the user learns it will not finish.
STALLED_AFTER_MINUTES = 60
SWEEP_EVERY_SECONDS = 300

_lock = threading.Lock()
_executor: ThreadPoolExecutor | None = None
_sweeper: threading.Thread | None = None


def _pool() -> ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(
                max_workers=get_settings().processing_workers,
                thread_name_prefix="cbc-document-job",
            )
        return _executor


def enqueue(job_id: str, owner_id: str, document_id: str) -> None:
    """Queue a created job; it runs when a worker is free."""
    _pool().submit(_run, job_id, owner_id, document_id)


def _run(job_id: str, owner_id: str, document_id: str) -> None:
    try:
        process_document_job(job_id, owner_id, document_id)
    except Exception as exc:
        # process_document_job records its own failures on the job; anything
        # escaping it would otherwise vanish into the executor's Future.
        tb_text = traceback.format_exc()
        print(f"Document job {job_id} raised outside its own error handling:\n{tb_text}")
        record_error(error=exc, traceback_text=tb_text, path=f"job:{job_id}", method="WORKER")


def resume_after_restart() -> tuple[int, int]:
    """Fail the jobs a restart interrupted and queue the ones that never
    started. Returns (failed, queued)."""
    with get_conn() as conn:
        failed = mark_stale_processing_jobs(
            conn, max_age_minutes=0, statuses=("running",),
            message="Verwerking onderbroken",
            error="De verwerking is onderbroken door een herstart van de server. Start hem opnieuw.",
        )
        queued = list_queued_jobs(conn)
    for job in queued:
        enqueue(job["id"], job["user_id"], job["document_id"])
    return failed, len(queued)


def start_stall_sweeper() -> None:
    """Fail stalled running jobs every few minutes, on a daemon thread."""
    global _sweeper
    with _lock:
        if _sweeper is not None:
            return
        _sweeper = threading.Thread(target=_sweep_forever, name="cbc-job-sweeper", daemon=True)
        _sweeper.start()


def _sweep_forever() -> None:
    while True:
        time.sleep(SWEEP_EVERY_SECONDS)
        try:
            with get_conn() as conn:
                mark_stale_processing_jobs(conn, max_age_minutes=STALLED_AFTER_MINUTES, statuses=("running",))
        except Exception as exc:
            # A failed sweep is retried on the next round; log it so a
            # broken database connection does not go unnoticed.
            tb_text = traceback.format_exc()
            print(f"Stalled-job sweep failed:\n{tb_text}")
            record_error(error=exc, traceback_text=tb_text, path="job-sweeper", method="WORKER")
