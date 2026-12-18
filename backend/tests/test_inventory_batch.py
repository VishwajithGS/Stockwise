"""apply_stock_changes: several changes at once, all or nothing."""

import pytest
from sqlalchemy import func, select

from app.core.errors import BadRequestError, InsufficientStockError, NotFoundError
from app.models import MovementReason, StockMovement
from app.services.inventory_service import StockChange, apply_stock_changes

SALE = MovementReason.SALE
DELIVERY = MovementReason.DELIVERY


def movement_count(db) -> int:
    return db.scalar(select(func.count()).select_from(StockMovement))


def test_running_balance_per_change(db, make_product):
    a = make_product(stock=10)
    b = make_product(stock=5)
    before = movement_count(db)

    movements = apply_stock_changes(
        db,
        [
            StockChange(a.id, -3, SALE, reference_id="INV1"),
            StockChange(b.id, 20, DELIVERY, reference_id="PO1"),
            StockChange(a.id, -7, SALE, reference_id="INV2"),
        ],
    )
    db.commit()

    assert [m.balance_after for m in movements] == [7, 25, 0]
    db.refresh(a)
    db.refresh(b)
    assert (a.current_stock, b.current_stock) == (0, 25)
    assert movement_count(db) == before + 3


def test_whole_batch_rejected_when_one_change_goes_negative(db, make_product):
    a = make_product(stock=10)
    b = make_product(stock=2)
    before = movement_count(db)

    with pytest.raises(InsufficientStockError) as exc:
        apply_stock_changes(
            db,
            [StockChange(a.id, -5, SALE), StockChange(b.id, -3, SALE)],
        )
    assert exc.value.details["product_id"] == b.id
    db.rollback()

    db.refresh(a)
    db.refresh(b)
    assert (a.current_stock, b.current_stock) == (10, 2)
    assert movement_count(db) == before


def test_later_change_sees_earlier_change_on_same_product(db, make_product):
    a = make_product(stock=4)
    with pytest.raises(InsufficientStockError):
        # each change fits on its own, together they do not
        apply_stock_changes(db, [StockChange(a.id, -3, SALE), StockChange(a.id, -3, SALE)])


def test_unknown_product_rejects_batch(db, make_product):
    a = make_product(stock=4)
    with pytest.raises(NotFoundError):
        apply_stock_changes(db, [StockChange(a.id, -1, SALE), StockChange(999_999, 1, DELIVERY)])


def test_zero_change_and_unexplained_adjustment_rejected(db, make_product):
    a = make_product(stock=4)
    with pytest.raises(BadRequestError):
        apply_stock_changes(db, [StockChange(a.id, 0, SALE)])
    with pytest.raises(BadRequestError):
        apply_stock_changes(db, [StockChange(a.id, 1, MovementReason.ADJUSTMENT, note="  ")])


def test_empty_batch_is_a_no_op(db):
    assert apply_stock_changes(db, []) == []
