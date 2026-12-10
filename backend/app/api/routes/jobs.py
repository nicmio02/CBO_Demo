from fastapi import APIRouter, Depends, HTTPException, Query

from backend.app.api.deps import get_user_id
from backend.app.database import get_conn, get_job, list_jobs
from backend.app.models import JobOut


router = APIRouter(prefix="/api/jobs", tags=["jobs"])

# One upload batch; the upload page polls all of its jobs in one request.
MAX_JOBS_PER_REQUEST = 100


@router.get("", response_model=list[JobOut])
def get_user_jobs(
    ids: str = Query(..., description="Comma-separated job ids"),
    user_id: str = Depends(get_user_id),
) -> list[JobOut]:
    job_ids = [job_id.strip() for job_id in ids.split(",") if job_id.strip()]
    if len(job_ids) > MAX_JOBS_PER_REQUEST:
        raise HTTPException(status_code=400, detail=f"Hooguit {MAX_JOBS_PER_REQUEST} jobs per verzoek.")
    with get_conn() as conn:
        return [JobOut(**job) for job in list_jobs(conn, user_id, job_ids)]


@router.get("/{job_id}", response_model=JobOut)
def get_user_job(job_id: str, user_id: str = Depends(get_user_id)) -> JobOut:
    with get_conn() as conn:
        job = get_job(conn, user_id, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job niet gevonden.")
        return JobOut(**job)
