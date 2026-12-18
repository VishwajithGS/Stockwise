import threading
from datetime import date

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.errors import BadRequestError, InsufficientStockError, NotFoundError
from app.models import Product, SimulationState, StockMovement
from app.models.enums import MovementReason
from app.services.inventory_service import apply_stock_change


def movements(db, product_id):
    return list(
        db.scalars(
            select(StockMovement)
            .where(StockMovement.product_id == product_id)
            .order_by(StockMovement.id)
        )
    )


def stock_of(db, product_id) -> int:
    db.expire_all()
    return db.get(Product, product_id).current_stock


# ---------- basic behaviour ----------


def test_change_updates_stock_and_writes_one_movement(db, make_product, make_user):
    product = make_product(stock=10)
    user = make_user()

    m = apply_stock_change(
        db, product_id=product.id, change=-3, reason=MovementReason.SALE,
        reference_id="INV-1", user_id=user.id,
    )
    db.commit()

    assert stock_of(db, product.id) == 7
    rows = movements(db, product.id)
    assert len(rows) == 2  # INITIAL + SALE
    assert (m.change, m.reason, m.balance_after, m.reference_id, m.user_id) == (
        -3, MovementReason.SALE, 7, "INV-1", user.id,
    )


def test_stock_cannot_go_negative(db, make_product):
    product = make_product(stock=3)

    with pytest.raises(InsufficientStockError) as exc:
        apply_stock_change(db, product_id=product.id, change=-4, reason=MovementReason.SALE)
    db.rollback()

    assert exc.value.details == {"product_id": product.id, "current_stock": 3, "requested_change": -4}
    assert stock_of(db, product.id) == 3
    assert len(movements(db, product.id)) == 1  # only the INITIAL movement


def test_stock_can_go_exactly_to_zero(db, make_product):
    product = make_product(stock=4)
    apply_stock_change(db, product_id=product.id, change=-4, reason=MovementReason.SALE)
    db.commit()
    assert stock_of(db, product.id) == 0


def test_zero_change_is_rejected(db, make_product):
    product = make_product(stock=1)
    with pytest.raises(BadRequestError):
        apply_stock_change(db, product_id=product.id, change=0, reason=MovementReason.SALE)


@pytest.mark.parametrize("note", [None, "", "   "])
def test_adjustment_requires_a_note(db, make_product, note):
    product = make_product(stock=1)
    with pytest.raises(BadRequestError) as exc:
        apply_stock_change(db, product_id=product.id, change=1, reason=MovementReason.ADJUSTMENT, note=note)
    assert exc.value.code == "reason_required"


def test_unknown_product_is_not_found(db):
    with pytest.raises(NotFoundError):
        apply_stock_change(db, product_id=999_999, change=1, reason=MovementReason.DELIVERY)


def test_every_change_is_recorded_and_ledger_matches_stock(db, make_product):
    product = make_product()
    changes = [
        (20, MovementReason.INITIAL), (-5, MovementReason.SALE), (12, MovementReason.DELIVERY),
        (-2, MovementReason.ADJUSTMENT), (-25, MovementReason.SALE),
    ]
    for change, reason in changes:
        apply_stock_change(db, product_id=product.id, change=change, reason=reason, note="count fix")
        db.commit()

    rows = movements(db, product.id)
    assert [r.change for r in rows] == [c for c, _ in changes]
    assert sum(r.change for r in rows) == stock_of(db, product.id) == 0
    running = 0
    for r in rows:
        running += r.change
        assert r.balance_after == running


def test_failed_change_inside_a_larger_transaction_rolls_back_everything(db, make_product):
    """apply_stock_change does not commit, so a later failure undoes earlier changes too."""
    a, b = make_product(stock=5), make_product(stock=1)
    apply_stock_change(db, product_id=a.id, change=-2, reason=MovementReason.SALE)
    with pytest.raises(InsufficientStockError):
        apply_stock_change(db, product_id=b.id, change=-2, reason=MovementReason.SALE)
    db.rollback()

    assert stock_of(db, a.id) == 5
    assert stock_of(db, b.id) == 1
    assert db.scalar(select(func.count(StockMovement.id))) == 2  # the two INITIAL rows


def test_stale_copy_in_session_is_refreshed_under_the_lock(db, session_factory, make_product):
    product = make_product(stock=10)
    db.get(Product, product.id)  # this session now caches current_stock == 10

    with session_factory() as other:
        apply_stock_change(other, product_id=product.id, change=-8, reason=MovementReason.SALE)
        other.commit()

    # The cached value is stale (10); the service must use the real value (2).
    with pytest.raises(InsufficientStockError):
        apply_stock_change(db, product_id=product.id, change=-5, reason=MovementReason.SALE)
    db.rollback()
    assert stock_of(db, product.id) == 2


def test_database_also_refuses_negative_stock(db, make_product):
    product = make_product(stock=1)
    with pytest.raises(IntegrityError):
        db.execute(text("UPDATE products SET current_stock = -1 WHERE id = :id"), {"id": product.id})
    db.rollback()


# ---------- simulation clock ----------


def test_occurred_at_defaults_to_configured_start_date(db, make_product):
    product = make_product()
    m = apply_stock_change(db, product_id=product.id, change=1, reason=MovementReason.DELIVERY)
    assert m.occurred_at.date() == settings.SIM_START_DATE


def test_occurred_at_follows_the_simulation_clock(db, make_product):
    db.add(SimulationState(id=1, sim_date=date(2010, 6, 15), start_date=date(2010, 6, 15)))
    db.commit()
    product = make_product()
    m = apply_stock_change(db, product_id=product.id, change=1, reason=MovementReason.DELIVERY)
    assert m.occurred_at.date() == date(2010, 6, 15)


# ---------- concurrency ----------


def _run_concurrently(session_factory, product_id, changes):
    """Apply each change in its own thread + session, all released at the same moment."""
    barrier = threading.Barrier(len(changes))
    results: list[str] = []
    lock = threading.Lock()

    def worker(change):
        with session_factory() as s:
            barrier.wait()
            try:
                apply_stock_change(s, product_id=product_id, change=change, reason=MovementReason.SALE if change < 0 else MovementReason.DELIVERY)
                s.commit()
                outcome = "ok"
            except InsufficientStockError:
                s.rollback()
                outcome = "rejected"
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(c,)) for c in changes]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(results) == len(changes), "a worker did not finish"
    return results


def test_concurrent_sales_never_oversell(db, session_factory, make_product):
    product = make_product(stock=5)

    results = _run_concurrently(session_factory, product.id, [-1] * 10)

    assert results.count("ok") == 5
    assert results.count("rejected") == 5
    assert stock_of(db, product.id) == 0
    sales = [m for m in movements(db, product.id) if m.reason == MovementReason.SALE]
    assert len(sales) == 5
    assert sorted(m.balance_after for m in sales) == [0, 1, 2, 3, 4]


def test_concurrent_mixed_changes_lose_no_updates(db, session_factory, make_product):
    product = make_product(stock=10)
    changes = [+3, -2] * 6  # net +6

    results = _run_concurrently(session_factory, product.id, changes)

    assert results.count("ok") == len(changes)
    assert stock_of(db, product.id) == 16
    rows = movements(db, product.id)
    assert len(rows) == 1 + len(changes)
    assert sum(r.change for r in rows) == 16
