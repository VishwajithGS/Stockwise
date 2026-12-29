"""Moving the simulation clock.

Starting a new timeline at date D (reset_timeline):
  1. Deletes the old timeline: sales, lost sales, purchase orders, every stock
     movement (stock -> 0), daily stock snapshots, market basket rules and trained
     forecasting models with their forecasts (offline evaluation reports stay). Users,
     products, suppliers, settings and job history stay. timeline_id goes up by one.
  2. Copies dataset history strictly before D from historical_sales into sales
     (source IMPORTED).
  3. Sets starting stock: STARTING_STOCK_DAYS x each product's average daily units
     over the STARTING_STOCK_WINDOW_DAYS before D, as INITIAL stock movements,
     computed from the sales just imported (data before D only).
  4. Sets sim_date = start_date = D and replays day D.

When the clock shows D, day D has been replayed. Advancing replays D+1, D+2, ...
committing after each day.

The API never runs these inside a request: request_start_date() / request_advance()
validate and queue a background job (app/jobs/simulation_jobs.py). set_start_date()
and advance() run synchronously for the seed CLI and the tests; both hold the
clock lock while they work.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from sqlalchemy import delete, func, insert, literal, select
from sqlalchemy.orm import Session

from app.core import business
from app.core.config import settings
from app.core.errors import BadRequestError, ConflictError
from app.models.enums import ModelRunKind, MovementReason, SaleSource
from app.models.decision import Alert, Recommendation
from app.models.forecast import ModelRun
from app.models.analytics import AssociationRule, DailyStock
from app.models.job_run import JobRun
from app.models.lost_sale import LostSale
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder
from app.models.sale import HistoricalSale, Sale
from app.models.user import User
from app.services import clock_service, inventory_service, job_service
from app.services.inventory_service import StockChange
from app.simulation import db_runner

START_DATE_JOB = "simulation.set_start_date"
ADVANCE_JOB = "simulation.advance"
ADVANCE_STEPS = (1, 7, 30)

ProgressFn = Callable[[int, int | None, str | None], None]


@dataclass(frozen=True)
class TimelineReset:
    start_date: date
    imported_sales: int
    products_stocked: int
    starting_units: int
    first_day: db_runner.DaySummary


# ---------- dates ----------


def history_range(db: Session) -> tuple[date, date] | None:
    """First and last day of the dataset history, or None when none is loaded."""
    first, last = db.execute(
        select(func.min(HistoricalSale.sold_at), func.max(HistoricalSale.sold_at))
    ).one()
    if first is None:
        return None
    return first.date(), last.date()


def allowed_start_range(db: Session) -> tuple[date, date] | None:
    """Earliest and latest valid start dates: a full starting-stock window of history
    is needed before the start, and the start must lie within the data."""
    span = history_range(db)
    if span is None:
        return None
    first, last = span
    return first + timedelta(days=settings.STARTING_STOCK_WINDOW_DAYS), last


def validate_start_date(db: Session, start: date) -> None:
    allowed = allowed_start_range(db)
    if allowed and not (allowed[0] <= start <= allowed[1]):
        raise BadRequestError(
            f"Start date must be between {allowed[0].isoformat()} and {allowed[1].isoformat()}.",
            code="start_date_out_of_range",
            details={"earliest": allowed[0].isoformat(), "latest": allowed[1].isoformat()},
        )


def days_remaining(db: Session) -> int | None:
    """Days the clock can still advance before running out of data."""
    span = history_range(db)
    state = clock_service.get_state(db)
    if span is None or state is None:
        return None
    return max((span[1] - state.sim_date).days, 0)


def starting_stock(total_units: int) -> int:
    """ceil(STARTING_STOCK_DAYS x total_units / STARTING_STOCK_WINDOW_DAYS)."""
    days, window = settings.STARTING_STOCK_DAYS, settings.STARTING_STOCK_WINDOW_DAYS
    return (days * total_units + window - 1) // window


# ---------- the work (callers hold the clock lock) ----------


def reset_timeline(db: Session, start: date) -> TimelineReset:
    """Start a new timeline at `start` (see module docstring). Commits once at the end."""
    clock_service.require_simulation(db, "Choosing a start date")
    validate_start_date(db, start)
    state = clock_service.ensure_state(db)
    cutoff = clock_service.day_start(start)

    # 1. Forget the old timeline (purchase order items and events cascade), and
    #    everything computed from it.
    db.execute(delete(Recommendation))
    db.execute(delete(Alert))
    db.execute(delete(ModelRun).where(ModelRun.kind == ModelRunKind.TRAINING))  # forecasts, stats cascade
    db.execute(delete(AssociationRule))
    db.execute(delete(DailyStock))
    db.execute(delete(LostSale))
    db.execute(delete(PurchaseOrder))
    db.execute(delete(Sale))
    inventory_service.reset_stock_ledger(db)

    # 2. Dataset history strictly before the start date becomes the app's past sales.
    db.execute(
        insert(Sale).from_select(
            ["product_id", "quantity", "unit_price", "invoice_no", "sold_at", "source"],
            select(
                HistoricalSale.product_id,
                HistoricalSale.quantity,
                HistoricalSale.unit_price,
                HistoricalSale.invoice_no,
                HistoricalSale.sold_at,
                literal(SaleSource.IMPORTED.value),
            )
            .where(HistoricalSale.sold_at < cutoff)
            .order_by(HistoricalSale.sold_at, HistoricalSale.id),
        )
    )
    # (rowcount is not reported for INSERT ... SELECT through the ORM, so count.)
    imported = db.scalar(select(func.count(Sale.id))) or 0

    # 3. Starting stock from the window before the start date (sales table only).
    window_start = clock_service.day_start(
        start - timedelta(days=settings.STARTING_STOCK_WINDOW_DAYS)
    )
    totals = db.execute(
        select(Sale.product_id, func.sum(Sale.quantity))
        .join(Product, Product.id == Sale.product_id)
        .where(Sale.sold_at >= window_start, Sale.sold_at < cutoff, Product.is_active.is_(True))
        .group_by(Sale.product_id)
        .order_by(Sale.product_id)
    ).all()
    note = (
        f"Starting stock: {settings.STARTING_STOCK_DAYS} days of average daily demand over "
        f"the {settings.STARTING_STOCK_WINDOW_DAYS} days before {start.isoformat()}"
    )
    changes = [
        StockChange(
            product_id=product_id,
            change=starting_stock(int(total)),
            reason=MovementReason.INITIAL,
            reference_id=f"START-{start.isoformat()}",
            note=note,
            occurred_at=cutoff,
        )
        for product_id, total in totals
        if starting_stock(int(total)) > 0
    ]
    inventory_service.apply_stock_changes(db, changes)

    # 4. Move the clock to D and replay day D.
    state.sim_date = start
    state.start_date = start
    state.timeline_id += 1
    db.flush()
    first_day = db_runner.replay_day(db, start)
    db.commit()

    return TimelineReset(
        start_date=start,
        imported_sales=int(imported),
        products_stocked=len(changes),
        starting_units=sum(c.change for c in changes),
        first_day=first_day,
    )


def advance_days(db: Session, days: int, progress: ProgressFn | None = None) -> dict:
    """Replay the next `days` days, committing after each one. Stops at the last
    day of the data. Returns a JSON-serialisable summary."""
    clock_service.require_simulation(db, "Advancing the clock")
    if days < 1:
        raise BadRequestError("Days must be at least 1.", code="invalid_days")
    remaining = days_remaining(db)
    if remaining is None:
        raise BadRequestError(
            "Set a start date before advancing the clock.", code="clock_not_started"
        )
    if remaining == 0:
        raise BadRequestError(
            "The clock is at the last day of the data; it cannot advance further.",
            code="end_of_data",
        )

    steps = min(days, remaining)
    from_date = clock_service.get_today(db)
    totals = {"units_sold": 0, "units_lost": 0, "units_received": 0, "purchase_orders_delivered": 0}
    lost_revenue = 0
    if progress:
        progress(0, steps, f"Replaying {steps} day(s)")
    for i in range(1, steps + 1):
        day = from_date + timedelta(days=i)
        summary = db_runner.replay_day(db, day)
        db.commit()
        for key in totals:
            totals[key] += getattr(summary, key)
        lost_revenue += summary.lost_revenue
        if progress:
            progress(i, steps, f"Replayed {day.isoformat()} ({i} of {steps})")

    return {
        "requested_days": days,
        "advanced_days": steps,
        "from_date": from_date.isoformat(),
        "to_date": (from_date + timedelta(days=steps)).isoformat(),
        "stopped_at_end_of_data": steps < days,
        **totals,
        "lost_revenue": str(lost_revenue),
    }


def reset_summary(result: TimelineReset) -> dict:
    first = asdict(result.first_day)
    first["day"] = result.first_day.day.isoformat()
    first["lost_revenue"] = str(result.first_day.lost_revenue)
    return {
        "start_date": result.start_date.isoformat(),
        "imported_sales": result.imported_sales,
        "products_stocked": result.products_stocked,
        "starting_units": result.starting_units,
        "first_day": first,
    }


# ---------- synchronous entry points (seed CLI, tests) ----------


@contextmanager
def holding_clock(db: Session) -> Iterator[None]:
    """Claim the clock lock for the duration of the block (409 if it is busy)."""
    clock_service.ensure_state(db)
    if not clock_service.try_claim_lock(db):
        db.rollback()
        raise ConflictError(
            "The simulation clock is busy. Try again when the current run finishes.",
            code="clock_busy",
        )
    db.commit()
    try:
        yield
    finally:
        db.rollback()
        clock_service.release_lock(db)
        db.commit()


def set_start_date(db: Session, start: date) -> TimelineReset:
    validate_start_date(db, start)
    with holding_clock(db):
        return reset_timeline(db, start)


def advance(db: Session, days: int) -> dict:
    with holding_clock(db):
        return advance_days(db, days)


# ---------- API entry points: validate, then queue a background job ----------


def request_start_date(db: Session, start: date, user: User) -> JobRun:
    clock_service.require_simulation(db, "Choosing a start date")
    validate_start_date(db, start)
    return job_service.enqueue(db, START_DATE_JOB, {"start_date": start.isoformat()}, user)


def request_advance(db: Session, days: int, user: User) -> JobRun:
    clock_service.require_simulation(db, "Advancing the clock")
    if days not in ADVANCE_STEPS:
        raise BadRequestError(
            f"Days must be one of {', '.join(map(str, ADVANCE_STEPS))}.", code="invalid_days"
        )
    remaining = days_remaining(db)
    if remaining is None or clock_service.is_default(db):
        raise BadRequestError("Set a start date before advancing the clock.", code="clock_not_started")
    if remaining == 0:
        raise BadRequestError(
            "The clock is at the last day of the data; it cannot advance further.",
            code="end_of_data",
        )
    return job_service.enqueue(db, ADVANCE_JOB, {"days": days}, user)


def clock_status(db: Session) -> dict:
    state = clock_service.get_state(db)
    span = history_range(db)
    allowed = allowed_start_range(db)
    last = job_service.last_clock_job(db)
    chain = job_service.followup_jobs(db, last)
    ctx = business.current()
    live = clock_service.is_live(db)
    return {
        "mode": state.mode.value if state else "SIMULATION",
        "setup_complete": bool(state and state.setup_complete),
        "live_since": state.live_since if state else None,
        "currency": ctx.currency,
        "timezone": ctx.tz_name,
        "today": clock_service.get_today(db),
        "start_date": state.start_date if state else None,
        "is_default": state is None,
        "is_running": bool(state and state.is_running),
        "active_job": job_service.active_clock_job(db),
        "last_job": last,
        "followup_job": chain[-1] if chain else None,
        "followup_jobs": chain,
        "data_first_day": span[0] if span else None,
        "data_last_day": span[1] if span else None,
        "earliest_start": allowed[0] if allowed else None,
        "latest_start": allowed[1] if allowed else None,
        "days_remaining": None if live else days_remaining(db),
        "default_start_date": settings.SIM_START_DATE,
    }
