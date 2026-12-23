"""DB runner and clock advance: sales limited by stock, lost sales, deliveries,
one commit per day, the end of the data, and no future data in the app."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.errors import BadRequestError, ConflictError
from app.models import (
    LostSale,
    MovementReason,
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseOrderStatus,
    Role,
    Sale,
    SaleSource,
    SimulationState,
    StockMovement,
    Supplier,
)
from app.services import clock_service, simulation_service
from app.simulation import db_runner
from tests.conftest import START


def day(n: int) -> date:
    return START + timedelta(days=n)


def count_rows(db, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where))


@pytest.fixture
def started(db, make_product, add_history, history_span):
    """Product P with 90 units in the window (starting stock 14) and a started clock."""
    p = make_product(sku="P")
    add_history(p, START - timedelta(days=10), 90)
    simulation_service.set_start_date(db, START)
    db.refresh(p)
    assert p.current_stock == 14
    return p


def test_replay_sells_up_to_stock_and_records_lost_sales(db, started, add_history):
    p = started
    add_history(p, day(1), 10, hour=9, price="2.00")
    add_history(p, day(1), 10, hour=11, price="2.00")

    simulation_service.advance(db, 1)
    db.refresh(p)

    sold = db.scalars(select(Sale).where(Sale.source == SaleSource.SIMULATED)).all()
    assert [(s.quantity, s.sold_at.hour) for s in sold] == [(10, 9), (4, 11)]
    lost = db.scalars(select(LostSale)).all()
    assert [(row.quantity, row.occurred_on, row.lost_revenue) for row in lost] == [
        (6, day(1), Decimal("12.00"))
    ]
    assert p.current_stock == 0
    assert clock_service.get_today(db) == day(1)


def test_replay_writes_a_sale_movement_per_line_with_running_balance(db, started, add_history):
    p = started
    add_history(p, day(1), 3, hour=9)
    add_history(p, day(1), 5, hour=10)
    simulation_service.advance(db, 1)

    moves = db.scalars(
        select(StockMovement)
        .where(StockMovement.product_id == p.id, StockMovement.reason == MovementReason.SALE)
        .order_by(StockMovement.id)
    ).all()
    assert [(m.change, m.balance_after) for m in moves] == [(-3, 11), (-5, 6)]
    assert all(m.occurred_at.date() == day(1) for m in moves)


def test_ordered_purchase_order_is_delivered_before_the_days_sales(db, started, add_history):
    p = started
    supplier = Supplier(name="S", avg_lead_time_days=3, lead_time_std_days=0, is_synthetic=True)
    db.add(supplier)
    db.flush()
    po = PurchaseOrder(supplier_id=supplier.id, status=PurchaseOrderStatus.ORDERED, expected_arrival=day(2))
    po.items = [PurchaseOrderItem(product_id=p.id, quantity=50, unit_cost=Decimal("1.00"))]
    db.add(po)
    db.commit()
    add_history(p, day(2), 60, hour=9)

    simulation_service.advance(db, 1)
    db.refresh(po)
    assert po.status == PurchaseOrderStatus.ORDERED  # not due yet

    simulation_service.advance(db, 1)
    db.refresh(po)
    db.refresh(p)
    assert po.status == PurchaseOrderStatus.DELIVERED
    assert po.delivered_at.date() == day(2)
    # 14 + 50 arrived before the 60-unit order: 60 sold, nothing lost.
    assert p.current_stock == 4
    assert count_rows(db, LostSale) == 0
    delivery = db.scalar(select(StockMovement).where(StockMovement.reason == MovementReason.DELIVERY))
    assert (delivery.change, delivery.reference_id) == (50, po.number)


def test_overdue_order_is_delivered_on_the_next_replayed_day(db, started):
    supplier = Supplier(name="S", avg_lead_time_days=3, lead_time_std_days=0)
    db.add(supplier)
    db.flush()
    po = PurchaseOrder(supplier_id=supplier.id, status=PurchaseOrderStatus.ORDERED, expected_arrival=START)
    po.items = [PurchaseOrderItem(product_id=started.id, quantity=5, unit_cost=Decimal("1.00"))]
    db.add(po)
    db.commit()
    simulation_service.advance(db, 1)
    db.refresh(po)
    assert po.status == PurchaseOrderStatus.DELIVERED


def test_inactive_products_demand_is_skipped(db, started, add_history):
    p = started
    p.is_active = False
    db.commit()
    add_history(p, day(1), 5)
    simulation_service.advance(db, 1)
    assert count_rows(db, Sale, Sale.source == SaleSource.SIMULATED) == 0
    assert count_rows(db, LostSale) == 0


def test_advance_replays_each_day_and_reports_totals(db, started, add_history):
    for n in range(1, 8):
        add_history(started, day(n), 1)
    result = simulation_service.advance(db, 7)
    assert result["advanced_days"] == 7
    assert result["units_sold"] == 7
    assert result["to_date"] == day(7).isoformat()
    assert clock_service.get_today(db) == day(7)


def test_failure_mid_advance_leaves_clock_on_last_completed_day(db, started, add_history, monkeypatch):
    for n in range(1, 6):
        add_history(started, day(n), 1)
    real = db_runner.replay_day

    def failing(session, d):
        if d == day(3):
            raise RuntimeError("disk full")
        return real(session, d)

    monkeypatch.setattr(db_runner, "replay_day", failing)
    with pytest.raises(RuntimeError):
        simulation_service.advance(db, 7)

    db.expire_all()
    assert clock_service.get_today(db) == day(2)
    assert count_rows(db, Sale, Sale.source == SaleSource.SIMULATED) == 2
    # the lock is released even though the run failed
    assert db.get(SimulationState, 1).is_running is False


def test_advance_stops_at_the_end_of_the_data(db, make_product, add_history, history_span):
    p = make_product()
    add_history(p, date(2011, 11, 1), 90)
    simulation_service.set_start_date(db, date(2011, 12, 5))

    result = simulation_service.advance(db, 7)
    assert result["advanced_days"] == 4
    assert result["stopped_at_end_of_data"] is True
    assert clock_service.get_today(db) == date(2011, 12, 9)
    with pytest.raises(BadRequestError) as exc:
        simulation_service.advance(db, 1)
    assert exc.value.code == "end_of_data"


def test_advance_needs_the_clock_lock(db, started):
    state = db.get(SimulationState, 1)
    state.is_running = True
    db.commit()
    with pytest.raises(ConflictError):
        simulation_service.advance(db, 1)


class TestNoFutureDataInTheApp:
    """Future dataset rows exist in historical_sales; the API must never show them."""

    @pytest.fixture
    def world(self, db, started, add_history):
        p = started
        for n in range(-5, 40):
            add_history(p, day(n), 20, hour=10)
        simulation_service.advance(db, 7)  # today = day 7; days 8..39 are the future
        return p

    def test_sales_api_never_returns_rows_after_today(self, client, make_user, headers_for, world):
        h = headers_for(make_user(Role.OWNER))
        rows = client.get("/api/sales", params={"page_size": 100}, headers=h).json()
        assert rows["total"] > 0
        assert max(r["sold_at"][:10] for r in rows["items"]) <= day(7).isoformat()
        # even when the filter asks for the future explicitly
        future = client.get(
            "/api/sales", params={"date_from": day(8).isoformat(), "date_to": day(39).isoformat()}, headers=h
        ).json()
        assert future["total"] == 0 and future["totals"]["units"] == 0

    def test_lost_sales_api_never_returns_rows_after_today(self, client, make_user, headers_for, world):
        h = headers_for(make_user(Role.INVENTORY_MANAGER))
        rows = client.get("/api/lost-sales", params={"page_size": 100}, headers=h).json()
        assert rows["total"] > 0
        assert max(r["occurred_on"] for r in rows["items"]) <= day(7).isoformat()
        assert rows["is_estimate"] is True
        future = client.get("/api/lost-sales", params={"date_from": day(8).isoformat()}, headers=h).json()
        assert future["total"] == 0

    def test_api_hides_future_rows_even_if_they_reach_the_tables(
        self, client, db, make_user, headers_for, world
    ):
        """Second line of defence: if a bug ever wrote rows dated after today, the
        list endpoints must still not show them."""
        from tests.conftest import at

        db.add(Sale(product_id=world.id, quantity=1, unit_price=Decimal("1.00"),
                    sold_at=at(day(20)), source=SaleSource.MANUAL, invoice_no="FUTURE"))
        db.add(LostSale(product_id=world.id, occurred_on=day(20), demand_at=at(day(20)), quantity=1,
                        unit_price=Decimal("1.00"), lost_revenue=Decimal("1.00"), invoice_no="FUTURE"))
        db.commit()
        h = headers_for(make_user(Role.OWNER))
        sales = client.get("/api/sales", params={"source": "MANUAL"}, headers=h).json()
        assert sales["total"] == 0 and sales["totals"]["units"] == 0
        lost = client.get("/api/lost-sales", params={"date_from": day(8).isoformat()}, headers=h).json()
        assert lost["total"] == 0 and lost["totals"]["units"] == 0

    def test_no_sale_or_lost_sale_row_exists_after_today(self, db, world):
        end = clock_service.visible_until(db)
        assert count_rows(db, Sale, Sale.sold_at >= end) == 0
        assert count_rows(db, LostSale, LostSale.occurred_on > day(7)) == 0

    def test_product_stock_reflects_only_replayed_days(self, db, world):
        db.refresh(world)
        moves = db.scalar(
            select(func.coalesce(func.sum(StockMovement.change), 0)).where(StockMovement.product_id == world.id)
        )
        assert world.current_stock == moves >= 0


def test_product_query_helper_not_used_for_unknown_products(db):
    # A day with no demand and no deliveries is fine even with no products at all.
    db.add(SimulationState(id=1, sim_date=START, start_date=START))
    db.commit()
    summary = db_runner.replay_day(db, day(1))
    assert summary.demand_lines == 0 and summary.units_sold == 0
    assert db.scalar(select(func.count(Product.id))) == 0
