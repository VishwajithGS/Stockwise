"""Runs queued jobs on an APScheduler BackgroundScheduler.

job_service.enqueue() writes a PENDING job_runs row, commits, then calls submit().
submit() hands the id to the scheduler's thread pool (or, with JOBS_RUN_INLINE,
runs it straight away in the calling thread: the tests use that).
"""

import logging
from datetime import datetime, timezone

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import update

from app.core import db as core_db
from app.core.config import settings
from app.core.errors import AppError
from app.jobs.registry import JobContext, get_job_type
from app.models.enums import JobStatus
from app.models.job_run import JobRun
from app.services import business_service, clock_service

logger = logging.getLogger("stockwise.jobs")

_scheduler: BackgroundScheduler | None = None


def _session():
    # Looked up at call time so the tests can point it at the test database.
    return core_db.SessionLocal()


def _now() -> datetime:
    # Wall-clock time: job timestamps are technical, not business time.
    return datetime.now(timezone.utc)


def start_scheduler() -> None:
    global _scheduler
    if settings.JOBS_RUN_INLINE or _scheduler is not None:
        return
    _scheduler = BackgroundScheduler(
        executors={"default": ThreadPoolExecutor(max_workers=settings.JOB_WORKERS)},
        job_defaults={"coalesce": False, "max_instances": 1, "misfire_grace_time": None},
        timezone="UTC",
    )
    _scheduler.start()
    logger.info("Job scheduler started (%d workers)", settings.JOB_WORKERS)


def schedule_interval(func, minutes: int, job_id: str, first_run: datetime | None = None) -> bool:
    """Run `func` every `minutes` on the scheduler (not in inline mode). Returns
    whether it was scheduled."""
    if _scheduler is None:
        return False
    _scheduler.add_job(func, "interval", minutes=minutes, id=job_id, name=job_id,
                       next_run_time=first_run or _now(), replace_existing=True)
    return True


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def submit(job_id: int) -> None:
    if settings.JOBS_RUN_INLINE or _scheduler is None:
        run_job(job_id)
    else:
        _scheduler.add_job(run_job, args=[job_id], id=f"job-{job_id}", name=f"job-{job_id}")


def _report_progress(job_id: int):
    def report(done: int, total: int | None, message: str | None) -> None:
        values: dict = {"progress": done}
        if total is not None:
            values["total"] = total
        if message is not None:
            values["message"] = message[:255]
        with _session() as s:
            s.execute(update(JobRun).where(JobRun.id == job_id).values(**values))
            s.commit()

    return report


def _queue_followup(db, parent: JobRun, parent_type, next_job) -> tuple[int | None, bool]:
    """Create the chained job. Returns (job id, whether the clock lock was handed over)."""
    name, params = next_job
    child_type = get_job_type(name)
    if child_type is None:
        logger.error("Job %s chained unknown job type '%s'", parent.id, name)
        return None, False
    child = JobRun(type=name, status=JobStatus.PENDING, params=params,
                   created_by=parent.created_by, parent_job_id=parent.id)
    db.add(child)
    db.commit()
    return child.id, bool(parent_type.uses_clock_lock and child_type.uses_clock_lock)


def run_job(job_id: int) -> None:
    """Execute one job and record the outcome. Never raises."""
    followup: int | None = None
    handed_over = False
    with _session() as db:
        job = db.get(JobRun, job_id)
        if job is None or job.status != JobStatus.PENDING:
            return
        job_type = get_job_type(job.type)
        job.status = JobStatus.RUNNING
        job.started_at = _now()
        db.commit()

        try:
            if job_type is None:
                raise RuntimeError(f"Unknown job type '{job.type}'.")
            ctx = JobContext(job_id, dict(job.params or {}), db, _report_progress(job_id))
            # Mode, currency, time zone and calendar for this job (core.business).
            with business_service.activate(db):
                result = job_type.handler(ctx)
            db.commit()
            job = db.get(JobRun, job_id, populate_existing=True)
            job.status = JobStatus.SUCCEEDED
            job.result = result
            if job.total is not None:
                job.progress = job.total
            job.finished_at = _now()
            db.commit()
            if ctx.next_job:
                followup, handed_over = _queue_followup(db, job, job_type, ctx.next_job)
        except Exception as exc:  # noqa: BLE001 - every failure is recorded on the job
            db.rollback()
            if isinstance(exc, AppError):
                logger.warning("Job %s (%s) failed: %s", job_id, getattr(job_type, "name", "?"), exc)
                error = exc.message
            else:
                logger.exception("Job %s failed", job_id)
                error = f"{type(exc).__name__}: {exc}"
            job = db.get(JobRun, job_id, populate_existing=True)
            job.status = JobStatus.FAILED
            job.error = error[:4000]
            job.finished_at = _now()
            db.commit()
        finally:
            if job_type is not None and job_type.uses_clock_lock and not handed_over:
                db.rollback()
                clock_service.release_lock(db)
                db.commit()
    if followup is not None:
        try:
            submit(followup)
        except Exception:  # noqa: BLE001 - never leave the lock held by a job that can't run
            logger.exception("Could not start chained job %s", followup)
            with _session() as db:
                db.execute(update(JobRun).where(JobRun.id == followup).values(
                    status=JobStatus.FAILED, error="Could not start the job.", finished_at=_now()))
                if handed_over:
                    clock_service.release_lock(db)
                db.commit()
