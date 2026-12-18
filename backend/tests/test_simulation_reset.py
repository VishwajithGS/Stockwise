"""set_start_date: no future sales leak into the app, starting stock, ledger, clock."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.errors import BadRequestError, ConflictError
from app.models import (
    HistoricalSale,
    MovementReason,
    Product,
    Sale,
    SaleSource,
    SimulationState,
    StockMovement,
)
from app.services import clock_service, simulation_service

START = date(2011, 1, 3)


def at(d: date, hour: int = 12) -> datetime:
    return datetime(d.year, d.month, d.day, hour, tzinfo=timezone.utc)


@pytest.fixture
def add_history(db):
    seq = iter(range(1, 10_000))

    def _add(product: Product, day: date, qty: int, hour: int = 12) -> None:
        db.add(
            HistoricalSale(
                product_id=product.id,
                invoice_no=f"H{next(seq)}",
                sold_at=at(day, hour),
                quantity=qty,
                unit_price=Decimal("1.50"),
            )
        )
        db.commit()

    return _add


@pytest.fixture
def history_span(add_history, make_product):
    """Anchor product with sales at both ends of a long span, so the allowed start
    range comfortably contains START."""
    anchor = make_product(sku="ANCHOR")
    add_history(anchor, date(2009, 12, 1), 1)
    add_history(anchor, date(2011, 12, 9), 1)
    return anchor


def test_only_history_before_start_is_imported(db, make_product, add_history, history_span):
    p = make_product()
    add_history(p, START - timedelta(days=1), 5, hour=23)  # last evening before start
    add_history(p, START, 7, hour=0)  # first minute of the start day
    add_history(p, START + timedelta(days=30), 9)

    result = simulation_service.set_start_date(db, START)

    sales = db.scalars(select(Sale).order_by(Sale.sold_at)).all()
    assert all(s.sold_at < clock_service.day_start(START) for s in sales)
    assert all(s.source == SaleSource.IMPORTED for s in sales)
    assert [s.quantity for s in sales if s.product_id == p.id] == [5]
    assert result.imported_sales == len(sales) == 2  # p's line + the anchor's first line


def test_no_sale_ever_visible_after_today(db, make_product, add_history, history_span):
    p = make_product()
    for offset in range(-98, 99, 7):  # includes the start day itself (offset 0)
        add_history(p, START + timedelta(days=offset), 3)
    simulation_service.set_start_date(db, START)

    latest = db.scalar(select(func.max(Sale.sold_at)))
    assert latest < clock_service.visible_until(db)
    assert clock_service.get_today(db) == START


def test_starting_stock_uses_only_the_window_before_start(db, make_product, add_history, history_span):
    window = settings.STARTING_STOCK_WINDOW_DAYS
    p = make_product()
    add_history(p, START - timedelta(days=window + 1), 1000)  # before the window: ignored
    add_history(p, START - timedelta(days=window), 40)  # first day of the window
    add_history(p, START - timedelta(days=1), 50)  # last day of the window
    add_history(p, START, 5000)  # on the start day: the future, ignored
    add_history(p, START + timedelta(days=10), 5000)  # future, ignored

    simulation_service.set_start_date(db, START)
    db.refresh(p)

    expected = simulation_service.starting_stock(90)
    assert expected == -(-settings.STARTING_STOCK_DAYS * 90 // window)  # ceil
    assert p.current_stock == expected


def test_starting_stock_recorded_as_initial_movements(db, make_product, add_history, history_span):
    stocked = make_product()
    dormant = make_product()
    add_history(stocked, START - timedelta(days=10), 90)
    add_history(dormant, START - timedelta(days=200), 90)  # outside the window

    result = simulation_service.set_start_date(db, START)

    movements = db.scalars(select(StockMovement).where(StockMovement.product_id == stocked.id)).all()
    assert len(movements) == 1
    m = movements[0]
    assert m.reason == MovementReason.INITIAL
    assert m.change == m.balance_after == simulation_service.starting_stock(90)
    assert m.occurred_at == clock_service.day_start(START)
    assert db.scalar(
        select(func.count()).select_from(StockMovement).where(StockMovement.product_id == dormant.id)
    ) == 0
    db.refresh(dormant)
    assert dormant.current_stock == 0
    assert result.products_stocked == 1


def test_inactive_products_get_no_starting_stock(db, make_product, add_history, history_span):
    p = make_product(is_active=False)
    add_history(p, START - timedelta(days=5), 90)
    simulation_service.set_start_date(db, START)
    db.refresh(p)
    assert p.current_stock == 0


def test_reset_wipes_previous_timeline(db, make_product, add_history, history_span):
    p = make_product(stock=500)  # an INITIAL movement from the old timeline
    add_history(p, START - timedelta(days=3), 90)
    db.add(Sale(product_id=p.id, quantity=1, unit_price=Decimal("1.00"),
                sold_at=at(START + timedelta(days=200)), source=SaleSource.MANUAL))
    db.commit()

    simulation_service.set_start_date(db, START)
    db.refresh(p)

    assert p.current_stock == simulation_service.starting_stock(90)
    assert db.scalar(select(func.count()).select_from(StockMovement).where(StockMovement.product_id == p.id)) == 1
    assert db.scalar(select(func.count()).select_from(Sale).where(Sale.source == SaleSource.MANUAL)) == 0


def test_reset_can_move_clock_backwards(db, make_product, add_history, history_span):
    p = make_product()
    add_history(p, date(2011, 2, 1), 10)
    simulation_service.set_start_date(db, date(2011, 6, 1))
    assert db.scalar(select(func.count()).select_from(Sale).where(Sale.product_id == p.id)) == 1

    simulation_service.set_start_date(db, START)
    state = db.get(SimulationState, 1)
    db.refresh(state)
    assert (state.sim_date, state.start_date) == (START, START)
    assert db.scalar(select(func.count()).select_from(Sale).where(Sale.product_id == p.id)) == 0


@pytest.mark.parametrize("bad", [date(2009, 12, 15), date(2012, 1, 1)])
def test_start_date_must_leave_a_window_and_be_within_data(db, history_span, bad):
    with pytest.raises(BadRequestError) as exc:
        simulation_service.set_start_date(db, bad)
    assert exc.value.code == "start_date_out_of_range"


def test_busy_clock_rejected(db, history_span):
    db.add(SimulationState(id=1, sim_date=START, start_date=START, is_running=True))
    db.commit()
    with pytest.raises(ConflictError) as exc:
        simulation_service.set_start_date(db, START)
    assert exc.value.code == "clock_busy"


def test_clock_api_reports_new_date(client, db, make_user, headers_for, history_span):
    simulation_service.set_start_date(db, date(2011, 3, 7))
    from app.models import Role

    r = client.get("/api/simulation/clock", headers=headers_for(make_user(Role.SALES_STAFF)))
    assert r.status_code == 200
    assert r.json()["today"] == "2011-03-07"
    assert r.json()["is_default"] is False
