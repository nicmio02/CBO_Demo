"""The processing queue: limited workers, failures isolated, restart recovery.

Processing itself is replaced by a stand-in that records how many jobs run at
once, so this checks the queue and not the parsers. Needs a throwaway
Postgres; it truncates the tables it touches.

    CBC_DATABASE_URL='postgresql://postgres:test@127.0.0.1:55432/cbctest?sslmode=disable' \
        .venv/bin/python -m pipeline.tests.test_job_queue
"""
from __future__ import annotations

import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.api.deps import AuthContext  # noqa: E402
from backend.app.api.routes import documents  # noqa: E402
from backend.app.api.routes.jobs import get_user_jobs  # noqa: E402
from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import create_job, get_conn, get_job, init_database, update_job  # noqa: E402
from backend.app.services import job_queue  # noqa: E402
from pipeline.tests.test_reprocess_preserves_edits import USER, _guard, _reset, _seed_document  # noqa: E402

WORKERS = 2


class FakeProcessing:
    """Stands in for process_document_job: sleeps, counts overlap, can fail."""

    def __init__(self, fail_document: str | None = None):
        self.fail_document = fail_document
        self.running = 0
        self.most_at_once = 0
        self.finished: list[str] = []
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.expected = 0

    def __call__(self, job_id: str, owner_id: str, document_id: str) -> None:
        with self.lock:
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        time.sleep(0.15)
        with self.lock:
            self.running -= 1
            self.finished.append(document_id)
            if len(self.finished) >= self.expected:
                self.done.set()
        if document_id == self.fail_document:
            raise RuntimeError("simulated crash outside the job's own error handling")


def _new_job(conn, document_id: str, status: str = "queued") -> str:
    job = create_job(conn, job_id=uuid.uuid4().hex, document_id=document_id, user_id=USER)
    if status != "queued":
        update_job(conn, user_id=USER, job_id=job["id"], status=status, progress=40, message="bezig")
    return job["id"]


def main() -> int:
    settings = get_settings()
    _guard(settings)
    init_database(settings=settings)
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    job_queue._executor = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="test-job")
    documents_ids = [f"doc-q{i}" for i in range(6)]
    with get_conn(settings) as conn:
        _reset(conn)
        conn.execute("TRUNCATE processing_jobs CASCADE")
        conn.commit()
        for document_id in documents_ids:
            _seed_document(conn, document_id)

    # Six jobs through a pool of two; one crashes.
    fake = FakeProcessing(fail_document="doc-q2")
    fake.expected = len(documents_ids)
    job_queue.process_document_job = fake
    with get_conn(settings) as conn:
        for document_id in documents_ids:
            job_queue.enqueue(_new_job(conn, document_id), USER, document_id)
    fake.done.wait(timeout=10)
    check(sorted(fake.finished) == sorted(documents_ids),
          f"every queued job runs, the crash included ({len(fake.finished)}/{len(documents_ids)})")
    check(fake.most_at_once <= WORKERS, f"no more than {WORKERS} run at once (most: {fake.most_at_once})")
    check(fake.most_at_once == WORKERS, "the workers are used in parallel")

    # A restart: a running job was interrupted, a queued one never started.
    with get_conn(settings) as conn:
        conn.execute("TRUNCATE processing_jobs CASCADE")
        conn.commit()
        interrupted = _new_job(conn, "doc-q0", status="running")
        waiting = _new_job(conn, "doc-q1")
    fake = FakeProcessing()
    fake.expected = 1
    job_queue.process_document_job = fake
    failed, queued = job_queue.resume_after_restart()
    fake.done.wait(timeout=10)
    with get_conn(settings) as conn:
        interrupted_job = get_job(conn, USER, interrupted)
    check((failed, queued) == (1, 1) and interrupted_job["status"] == "failed"
          and interrupted_job["message"] == "Verwerking onderbroken",
          f"after a restart the interrupted job fails with a clear message ({interrupted_job['message']})")
    check(fake.finished == ["doc-q1"], "and the job that never started is queued again")

    # A second click on a document whose job is waiting returns that job.
    with get_conn(settings) as conn:
        conn.execute("UPDATE documents SET project_id = 'p' WHERE id = 'doc-q3'")
        conn.commit()
        pending = _new_job(conn, "doc-q3")
        count_before = conn.execute("SELECT count(*) AS n FROM processing_jobs").fetchone()["n"]
    again = documents.process_document("doc-q3", None, current_user=AuthContext(user_id=USER))
    with get_conn(settings) as conn:
        count_after = conn.execute("SELECT count(*) AS n FROM processing_jobs").fetchone()["n"]
    check(again.id == pending and count_after == count_before,
          "processing a document that already has a waiting job returns that job")

    # The batch status endpoint returns the asked jobs that are the user's.
    jobs = get_user_jobs(ids=f"{interrupted},{waiting},not-a-job", user_id=USER)
    check(sorted(job.id for job in jobs) == sorted([interrupted, waiting]),
          "one request returns the status of several jobs")

    print()
    print("PASS" if not failures else f"FAIL  {failures} check(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
