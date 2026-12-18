"""The single entry point for every stock change.

apply_stock_changes() is the ONLY code allowed to modify Product.current_stock
(apply_stock_change() is a one-item wrapper around it). The one exception is
reset_stock_ledger(), used only when the simulation clock starts a new timeline.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, InsufficientStockError, NotFoundError
from app.models.enums import MovementReason
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.services import clock_service


@dataclass(frozen=True)
class StockChange:
    product_id: int
    change: int
    reason: MovementReason
    reference_id: str | None = None
    user_id: int | None = None
    note: str | None = None
    occurred_at: datetime | None = None


def _validate(change: StockChange) -> None:
    if change.change == 0:
        raise BadRequestError("Stock change cannot be zero.", code="zero_change")
    if change.reason == MovementReason.ADJUSTMENT and not (change.note and change.note.strip()):
        raise BadRequestError(
            "A reason is required for manual stock adjustments.", code="reason_required"
        )


def apply_stock_changes(db: Session, changes: Sequence[StockChange]) -> list[StockMovement]:
    """Apply several stock changes, all or nothing, inside the caller's transaction.

    - Locks every affected product row (SELECT ... FOR UPDATE, in id order so two
      callers can't deadlock) until the transaction ends; concurrent changes to the
      same product run one after another.
    - Applies the changes in the order given and writes one StockMovement per change
      with the running balance.
    - Rejects the whole batch if any change would make stock negative
      (InsufficientStockError) or names an unknown product (NotFoundError).
    - Flushes but does NOT commit: the calling service commits. On error the caller
      must roll back (the request session does this automatically).
    - occurred_at defaults to the simulation clock's "now".
    """
    if not changes:
        return []
    for c in changes:
        _validate(c)

    ids = sorted({c.product_id for c in changes})
    products = {
        p.id: p
        for p in db.scalars(
            select(Product)
            .where(Product.id.in_(ids))
            .order_by(Product.id)
            .with_for_update()
            # Re-read the rows even if this session already holds (possibly stale) copies.
            .execution_options(populate_existing=True)
        )
    }
    missing = [i for i in ids if i not in products]
    if missing:
        raise NotFoundError("Product not found.", details={"product_ids": missing})

    balances = {pid: p.current_stock for pid, p in products.items()}
    default_time: datetime | None = None
    movements: list[StockMovement] = []
    for c in changes:
        new_balance = balances[c.product_id] + c.change
        if new_balance < 0:
            raise InsufficientStockError(
                f"Not enough stock: {balances[c.product_id]} available, "
                f"tried to remove {-c.change}.",
                details={
                    "product_id": c.product_id,
                    "current_stock": balances[c.product_id],
                    "requested_change": c.change,
                },
            )
        balances[c.product_id] = new_balance
        if c.occurred_at is None and default_time is None:
            default_time = clock_service.get_now(db)
        movements.append(
            StockMovement(
                product_id=c.product_id,
                change=c.change,
                reason=c.reason,
                reference_id=c.reference_id,
                user_id=c.user_id,
                note=c.note.strip() if c.note else None,
                balance_after=new_balance,
                occurred_at=c.occurred_at or default_time,
            )
        )

    for pid, balance in balances.items():
        products[pid].current_stock = balance
    db.add_all(movements)
    db.flush()
    return movements


def apply_stock_change(
    db: Session,
    *,
    product_id: int,
    change: int,
    reason: MovementReason,
    reference_id: str | None = None,
    user_id: int | None = None,
    note: str | None = None,
    occurred_at: datetime | None = None,
) -> StockMovement:
    """Change one product's stock and record a StockMovement (see apply_stock_changes)."""
    return apply_stock_changes(
        db,
        [
            StockChange(
                product_id=product_id,
                change=change,
                reason=reason,
                reference_id=reference_id,
                user_id=user_id,
                note=note,
                occurred_at=occurred_at,
            )
        ],
    )[0]


def reset_stock_ledger(db: Session) -> None:
    """Start a new timeline: delete every stock movement and set all stock to zero.

    Only clock_service.set_start_date calls this. Stock is then rebuilt with
    INITIAL movements through apply_stock_changes, so the ledger stays complete
    for the new timeline. Does not commit.
    """
    db.execute(delete(StockMovement))
    db.execute(update(Product).values(current_stock=0))
    db.expire_all()
