"""Queueing and reading background jobs (see app/jobs/registry.py for job types)."""

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.jobs import runner
from app.jobs.registry import clock_job_type_names, get_job_type
from app.models.enums import JobStatus
from app.models.job_run import JobRun
from app.models.user import User
from app.services import clock_service

logger = logging.getLogger("stockwise.jobs")

ACTIVE = (JobStatus.PENDING, JobStatus.RUNNING)


def enqueue(db: Session, job_type: str, params: dict[str, Any], user: User | None) -> JobRun:
    """Queue a job and start it. Commits.

    For clock job types the clock lock is claimed in the same transaction as the
    job row, so a second clock request gets 409 clock_busy straight away.
    """
    jt = get_job_type(job_type)
    if jt is None:
        raise BadRequestError(f"Unknown job type '{job_type}'.", code="unknown_job_type")

    if jt.uses_clock_lock:
        clock_service.ensure_state(db)
        if not clock_service.try_claim_lock(db):
            db.rollback()
            raise ConflictError(
                "The simulation clock is busy. Try again when the current run finishes.",
                code="clock_busy",
                details={"active_job": _active_clock_job_id(db)},
            )

    job = JobRun(
        type=job_type,
        status=JobStatus.PENDING,
        params=params,
        created_by=user.id if user else None,
    )
    db.add(job)
    db.commit()

    try:
        runner.submit(job.id)
    except Exception:  # noqa: BLE001
        logger.exception("Could not start job %s", job.id)
        db.rollback()
        db.execute(
            update(JobRun)
            .where(JobRun.id == job.id)
            .values(status=JobStatus.FAILED, error="Could not start the job.",
                    finished_at=datetime.now(timezone.utc))
        )
        if jt.uses_clock_lock:
            clock_service.release_lock(db)
        db.commit()

    return get_job(db, job.id)


def get_job(db: Session, job_id: int) -> JobRun:
    job = db.get(JobRun, job_id, populate_existing=True)
    if job is None:
        raise NotFoundError("Job not found.")
    return job


def list_jobs(db: Session, *, job_type: str | None = None, limit: int = 20) -> list[JobRun]:
    query = select(JobRun).order_by(JobRun.id.desc()).limit(limit)
    if job_type:
        query = query.where(JobRun.type == job_type)
    return list(db.scalars(query))


def _active_clock_job_id(db: Session) -> int | None:
    names = clock_job_type_names()
    if not names:
        return None
    return db.scalar(
        select(JobRun.id)
        .where(JobRun.type.in_(names), JobRun.status.in_(ACTIVE))
        .order_by(JobRun.id.desc())
        .limit(1)
    )


def active_clock_job(db: Session) -> JobRun | None:
    job_id = _active_clock_job_id(db)
    return get_job(db, job_id) if job_id else None


def last_clock_job(db: Session) -> JobRun | None:
    """The latest clock job someone started (follow-up jobs are reported with it)."""
    names = clock_job_type_names()
    if not names:
        return None
    return db.scalar(
        select(JobRun)
        .where(JobRun.type.in_(names), JobRun.parent_job_id.is_(None))
        .order_by(JobRun.id.desc())
        .limit(1)
    )


def followup_jobs(db: Session, job: JobRun | None, limit: int = 5) -> list[JobRun]:
    """The chain of jobs queued automatically after `job` (child, grandchild, ...)."""
    chain: list[JobRun] = []
    current = job
    while current is not None and len(chain) < limit:
        current = db.scalar(
            select(JobRun).where(JobRun.parent_job_id == current.id).order_by(JobRun.id.desc()).limit(1)
        )
        if current is not None:
            chain.append(current)
    return chain


def followup_job(db: Session, job: JobRun | None) -> JobRun | None:
    """The last job in the chain after `job` (the one that finishes the chain)."""
    chain = followup_jobs(db, job)
    return chain[-1] if chain else None


def recover_interrupted(db: Session) -> int:
    """On startup: jobs left PENDING/RUNNING by a stopped server can never finish,
    so mark them FAILED and free the clock lock. Returns how many were marked."""
    marked = db.execute(
        update(JobRun)
        .where(JobRun.status.in_(ACTIVE))
        .values(
            status=JobStatus.FAILED,
            error="Interrupted: the server stopped before the job finished.",
            finished_at=datetime.now(timezone.utc),
        )
        .returning(JobRun.id)
    ).all()
    clock_service.release_lock(db)
    db.commit()
    if marked:
        logger.warning("Marked %d interrupted job(s) as failed", len(marked))
    return len(marked)
