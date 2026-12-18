"""Moving the simulation clock.

set_start_date() starts a new timeline at date D:
  1. Deletes the old timeline: every sale and every stock movement (stock -> 0).
  2. Copies dataset history strictly before D from historical_sales into sales
     (source IMPORTED). Nothing on or after D is copied, so the app cannot see it.
  3. Sets starting stock: STARTING_STOCK_DAYS x each product's average daily units
     over the STARTING_STOCK_WINDOW_DAYS before D, as INITIAL stock movements. The
     average is read from the sales just imported, i.e. only from data before D.
  4. Sets the clock: sim_date = start_date = D.

Users, products, suppliers, categories and settings are kept. Replaying day D
itself and advancing the clock arrive with the replay engine (Phase 2b).
"""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import delete, func, insert, literal, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import BadRequestError, ConflictError
from app.models.enums import MovementReason, SaleSource
from app.models.product import Product
from app.models.sale import HistoricalSale, Sale
from app.models.simulation_state import SimulationState
from app.services import clock_service, inventory_service
from app.services.inventory_service import StockChange


@dataclass(frozen=True)
class TimelineReset:
    start_date: date
    imported_sales: int
    products_stocked: int
    starting_units: int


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


def starting_stock(total_units: int) -> int:
    """ceil(STARTING_STOCK_DAYS x total_units / STARTING_STOCK_WINDOW_DAYS)."""
    days, window = settings.STARTING_STOCK_DAYS, settings.STARTING_STOCK_WINDOW_DAYS
    return (days * total_units + window - 1) // window


def _lock_state(db: Session, start: date) -> SimulationState:
    state = db.execute(
        select(SimulationState)
        .where(SimulationState.id == clock_service.STATE_ID)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if state is None:
        state = SimulationState(id=clock_service.STATE_ID, sim_date=start, start_date=start)
        db.add(state)
        db.flush()
    elif state.is_running:
        raise ConflictError(
            "The simulation clock is busy. Try again when the current run finishes.",
            code="clock_busy",
        )
    return state


def set_start_date(db: Session, start: date) -> TimelineReset:
    """Start a new timeline at `start` (see module docstring). Commits."""
    allowed = allowed_start_range(db)
    if allowed and not (allowed[0] <= start <= allowed[1]):
        raise BadRequestError(
            f"Start date must be between {allowed[0].isoformat()} and {allowed[1].isoformat()}.",
            code="start_date_out_of_range",
            details={"earliest": allowed[0].isoformat(), "latest": allowed[1].isoformat()},
        )

    state = _lock_state(db, start)
    cutoff = clock_service.day_start(start)

    # 1. Forget the old timeline.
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

    # 4. Move the clock.
    state.sim_date = start
    state.start_date = start
    state.is_running = False
    db.commit()

    return TimelineReset(
        start_date=start,
        imported_sales=int(imported or 0),
        products_stocked=len(changes),
        starting_units=sum(c.change for c in changes),
    )
