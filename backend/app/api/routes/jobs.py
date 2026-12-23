from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_manager
from app.core.db import get_db
from app.schemas.job import JobRead
from app.services import job_service

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[JobRead], dependencies=[Depends(require_manager)])
def list_jobs(
    type: str | None = Query(None, max_length=64, description="Filter by job type"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return job_service.list_jobs(db, job_type=type, limit=limit)


@router.get("/{job_id}", response_model=JobRead, dependencies=[Depends(get_current_user)])
def get_job(job_id: int, db: Session = Depends(get_db)):
    """Any signed-in user may poll a job (the clock widget shows clock jobs to everyone)."""
    return job_service.get_job(db, job_id)
