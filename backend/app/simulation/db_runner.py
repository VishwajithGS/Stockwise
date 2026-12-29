"""Runs the replay engine against the database for the live simulation clock.

replay_day(db, day) loads the day's inputs, calls engine.simulate_day() and saves
the outcome. It does not commit: simulation_service commits once per day, so a
failure part-way through an advance leaves the clock on the last completed day.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, insert, select, text
from sqlalchemy.orm import Session, selectinload

from app.models.enums import MovementReason, PurchaseOrderStatus, SaleSource
from app.models.lost_sale import LostSale
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder, PurchaseOrderEvent
from app.models.sale import HistoricalSale, Sale
from app.models.simulation_state import SimulationState
from app.services import clock_service, inventory_service
from app.services.inventory_service import StockChange
from app.simulation.engine import Arrival, DayResult, DemandLine, simulate_day

DELIVERY_NOTE = "Received (simulation)"

# Closing stock of every product for one day (see models.analytics.DailyStock).
SNAPSHOT_SQL = text(
    """
    INSERT INTO daily_stock (day, product_id, closing_stock)
    SELECT :day, id, current_stock FROM products
    ON CONFLICT (day, product_id) DO UPDATE SET closing_stock = EXCLUDED.closing_stock
    """
)


@dataclass(frozen=True)
class DaySummary:
    day: date
    demand_lines: int
    units_sold: int
    units_lost: int
    units_received: int
    lost_revenue: Decimal
    purchase_orders_delivered: int


def load_demand(db: Session, day: date) -> list[DemandLine]:
    """The day's historical sales lines for active products (inactive products are
    not on sale, so their demand is skipped)."""
    start = clock_service.day_start(day)
    end = clock_service.day_start(day + timedelta(days=1))
    rows = db.execute(
        select(
            HistoricalSale.product_id,
            HistoricalSale.quantity,
            HistoricalSale.unit_price,
            HistoricalSale.invoice_no,
            HistoricalSale.sold_at,
        )
        .join(Product, Product.id == HistoricalSale.product_id)
        .where(HistoricalSale.sold_at >= start, HistoricalSale.sold_at < end, Product.is_active.is_(True))
        .order_by(HistoricalSale.sold_at, HistoricalSale.id)
    ).all()
    return [DemandLine(*row) for row in rows]


def load_arrivals(db: Session, day: date) -> tuple[list[PurchaseOrder], list[Arrival]]:
    """ORDERED purchase orders that really arrive on or before `day` (locked until
    commit). The real date is actual_arrival; expected_arrival is only the promise
    (orders created before actual_arrival existed use the promise)."""
    orders = list(
        db.scalars(
            select(PurchaseOrder)
            .where(
                PurchaseOrder.status == PurchaseOrderStatus.ORDERED,
                func.coalesce(PurchaseOrder.actual_arrival, PurchaseOrder.expected_arrival) <= day,
            )
            .order_by(PurchaseOrder.id)
            .with_for_update()
            .options(selectinload(PurchaseOrder.items))
        )
    )
    arrivals = [
        Arrival(po.id, item.product_id, item.quantity) for po in orders for item in po.items
    ]
    return orders, arrivals


def snapshot_closing_stock(db: Session, day: date) -> None:
    """Record every product's current stock as the closing stock of `day`."""
    db.execute(SNAPSHOT_SQL, {"day": day})


def replay_day(db: Session, day: date) -> DaySummary:
    """Replay one simulated day and move the clock to it. Does not commit.

    First it records the closing stock of the previous day (when that day belongs
    to the timeline): everything done while the clock showed it is final now.
    Simulation only: live data is never replayed.
    """
    clock_service.require_simulation(db, "Replaying a day")
    state = db.get(SimulationState, clock_service.STATE_ID)
    previous = day - timedelta(days=1)
    if previous >= state.start_date:
        snapshot_closing_stock(db, previous)

    demand = load_demand(db, day)
    orders, arrivals = load_arrivals(db, day)

    product_ids = sorted({d.product_id for d in demand} | {a.product_id for a in arrivals})
    stock = dict(
        db.execute(
            select(Product.id, Product.current_stock)
            .where(Product.id.in_(product_ids))
            .order_by(Product.id)
            .with_for_update()
        ).all()
    ) if product_ids else {}

    result: DayResult = simulate_day(day, stock, arrivals, demand)
    day_start = clock_service.day_start(day)
    po_numbers = {po.id: po.number for po in orders}

    # Stock: deliveries first (start of day), then each sale line in time order.
    changes = [
        StockChange(
            product_id=a.product_id,
            change=a.quantity,
            reason=MovementReason.DELIVERY,
            reference_id=po_numbers[a.purchase_order_id],
            note=DELIVERY_NOTE,
            occurred_at=day_start,
        )
        for a in result.received
    ] + [
        StockChange(
            product_id=s.product_id,
            change=-s.quantity,
            reason=MovementReason.SALE,
            reference_id=s.invoice_no,
            occurred_at=s.sold_at,
        )
        for s in result.fulfilled
    ]
    inventory_service.apply_stock_changes(db, changes)

    if result.fulfilled:
        db.execute(
            insert(Sale),
            [
                {
                    "product_id": s.product_id,
                    "quantity": s.quantity,
                    "unit_price": s.unit_price,
                    "invoice_no": s.invoice_no,
                    "sold_at": s.sold_at,
                    "source": SaleSource.SIMULATED,
                }
                for s in result.fulfilled
            ],
        )
    if result.lost:
        db.execute(
            insert(LostSale),
            [
                {
                    "product_id": lost.product_id,
                    "occurred_on": day,
                    "demand_at": lost.demand_at,
                    "quantity": lost.quantity,
                    "unit_price": lost.unit_price,
                    "invoice_no": lost.invoice_no,
                    "lost_revenue": lost.lost_revenue,
                }
                for lost in result.lost
            ],
        )

    for po in orders:
        po.status = PurchaseOrderStatus.DELIVERED
        po.delivered_at = day_start
        db.add(
            PurchaseOrderEvent(
                purchase_order_id=po.id,
                from_status=PurchaseOrderStatus.ORDERED,
                to_status=PurchaseOrderStatus.DELIVERED,
                user_id=None,
                occurred_at=day_start,
                note=DELIVERY_NOTE,
            )
        )

    state.sim_date = day
    db.flush()

    return DaySummary(
        day=day,
        demand_lines=len(demand),
        units_sold=result.units_sold,
        units_lost=result.units_lost,
        units_received=result.units_received,
        lost_revenue=sum((lost.lost_revenue for lost in result.lost), Decimal("0.00")),
        purchase_orders_delivered=len(orders),
    )
