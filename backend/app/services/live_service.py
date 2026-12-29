"""Live mode's nightly refresh (the live counterpart of advancing the clock).

In simulation, every clock advance replays days and then refreshes forecasts,
recommendations and alerts. In live mode nothing is replayed: the business records
its own sales. Instead a nightly job (live.nightly, after LIVE_NIGHTLY_HOUR in the
business's time zone) does what the replay did at the end of a day, then refreshes:

  1. records the closing stock of every finished day not yet recorded (daily_stock),
     rebuilt from the stock ledger, so stockout days and stock history work;
  2. rebuilds the trading calendar (store_days) from the recorded sales;
  3. when the model is due for retraining (weekly), chooses the forecast products
     again (forecast_service.select_live_forecast_products);
  4. chains forecast.generate (which retrains weekly and chains decisions.generate),
     or decisions.generate straight away when no product qualifies for forecasts.

tick() runs every LIVE_TICK_MINUTES on the background scheduler and once at
startup. It queues the job once per business date: a missed night (server down at
2 AM) runs at the next tick, and a failing night is retried at most
MAX_NIGHTLY_ATTEMPTS times.
"""

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import db as core_db
from app.core.config import settings
from app.core.errors import ConflictError
from app.models.analytics import DailyStock
from app.models.enums import JobStatus
from app.models.job_run import JobRun
from app.services import (
    business_service,
    calendar_service,
    clock_service,
    decision_service,
    forecast_service,
    job_service,
)

logger = logging.getLogger("stockwise.live")

NIGHTLY_JOB = "live.nightly"
MAX_NIGHTLY_ATTEMPTS = 3
MAX_SNAPSHOT_DAYS = 366

# Closing stock of a finished day = stock now minus every change made after it.
# Products whose first movement came later did not exist yet and are skipped.
SNAPSHOT_SQL = text(
    """
    INSERT INTO daily_stock (day, product_id, closing_stock)
    SELECT CAST(:day AS date), p.id, GREATEST(p.current_stock - coalesce(m.after, 0), 0)
    FROM products p
    LEFT JOIN (
        SELECT product_id, sum(change) AS after
        FROM stock_movements WHERE occurred_at >= :t_next
        GROUP BY product_id
    ) m ON m.product_id = p.id
    WHERE EXISTS (SELECT 1 FROM stock_movements s WHERE s.product_id = p.id AND s.occurred_at < :t_next)
    ON CONFLICT DO NOTHING
    """
)


def snapshot_finished_days(db: Session) -> list[date]:
    """Record closing stock for every finished day since live setup (or the last
    recorded day) up to yesterday. Flushes. Returns the days written."""
    state = clock_service.get_state(db)
    today = clock_service.get_today(db)
    last = db.scalar(select(func.max(DailyStock.day)))
    first = (last + timedelta(days=1)) if last else (state.live_since or today)
    first = max(first, today - timedelta(days=MAX_SNAPSHOT_DAYS))
    days = []
    d = first
    while d < today:
        db.execute(SNAPSHOT_SQL, {"day": d, "t_next": clock_service.day_start(d + timedelta(days=1))})
        days.append(d)
        d += timedelta(days=1)
    db.flush()
    return days


def nightly(db: Session) -> tuple[dict, str | None]:
    """Steps 1-3. Commits. Returns (summary, the job type to chain or None)."""
    state = clock_service.get_state(db)
    if not clock_service.is_live(db) or not state.setup_complete:
        return {"skipped": "Not live yet."}, None
    today = clock_service.get_today(db)
    days = snapshot_finished_days(db)
    store_days, open_days = calendar_service.rebuild_store_days(db)
    db.commit()
    selected = None
    if forecast_service.needs_training(db):
        selected = len(forecast_service.select_live_forecast_products(db))
        db.commit()
    summary = {
        "for_date": today.isoformat(),
        "closing_stock_days": [d.isoformat() for d in days],
        "store_days": store_days,
        "open_days": open_days,
        "forecast_products_selected": selected,
    }
    if settings.FORECAST_AFTER_CLOCK_JOBS and forecast_service.has_forecast_products(db):
        return summary, forecast_service.GENERATE_JOB
    if settings.DECISIONS_AFTER_CLOCK_JOBS:
        return summary, decision_service.DECISIONS_JOB
    return summary, None


def _already_handled(db: Session, for_date: date) -> bool:
    rows = db.execute(
        select(JobRun.status)
        .where(JobRun.type == NIGHTLY_JOB, JobRun.params["for_date"].astext == for_date.isoformat())
    ).scalars().all()
    if any(s in (JobStatus.PENDING, JobStatus.RUNNING, JobStatus.SUCCEEDED) for s in rows):
        return True
    return sum(s == JobStatus.FAILED for s in rows) >= MAX_NIGHTLY_ATTEMPTS


def request_nightly(db: Session, trigger: str, user=None):
    """Queue the nightly job for today (raises ConflictError when the clock is busy)."""
    today = clock_service.get_today(db)
    return job_service.enqueue(db, NIGHTLY_JOB, {"for_date": today.isoformat(), "trigger": trigger}, user)


def tick() -> int | None:
    """Scheduler entry point: queue tonight's refresh if it is due. Never raises."""
    try:
        with core_db.SessionLocal() as db, business_service.activate(db) as ctx:
            state = clock_service.get_state(db)
            if not ctx.is_live or state is None or not state.setup_complete:
                return None
            local: datetime = clock_service.wall_now(ctx.zone)
            if local.hour < settings.LIVE_NIGHTLY_HOUR or _already_handled(db, local.date()):
                return None
            try:
                job = request_nightly(db, "schedule")
            except ConflictError:
                return None  # something else holds the clock; the next tick tries again
            logger.info("Queued the nightly refresh for %s (job %s)", local.date().isoformat(), job.id)
            return job.id
    except Exception:  # noqa: BLE001 - the scheduler must keep running
        logger.exception("Nightly tick failed")
        return None
