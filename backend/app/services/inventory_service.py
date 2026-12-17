"""The single entry point for every stock change.

apply_stock_change() is the ONLY code allowed to modify Product.current_stock.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, InsufficientStockError, NotFoundError
from app.models.enums import MovementReason
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.services import clock_service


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
    """Change a product's stock and record a StockMovement, inside the caller's transaction.

    - Locks the product row (SELECT ... FOR UPDATE) until the transaction ends, so
      concurrent changes to the same product run one after another.
    - Rejects any change that would make stock negative (InsufficientStockError).
    - Flushes but does NOT commit: the calling service commits, so several changes
      (e.g. the lines of one sale) succeed or fail together. On error the caller
      must roll back (the request session does this automatically).
    - occurred_at defaults to the simulation clock's "now".
    """
    if change == 0:
        raise BadRequestError("Stock change cannot be zero.", code="zero_change")
    if reason == MovementReason.ADJUSTMENT and not (note and note.strip()):
        raise BadRequestError(
            "A reason is required for manual stock adjustments.", code="reason_required"
        )

    product = db.execute(
        select(Product)
        .where(Product.id == product_id)
        .with_for_update()
        # Re-read the row even if this session already holds a (possibly stale) copy.
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if product is None:
        raise NotFoundError("Product not found.")

    new_balance = product.current_stock + change
    if new_balance < 0:
        raise InsufficientStockError(
            f"Not enough stock: {product.current_stock} available, "
            f"tried to remove {-change}.",
            details={
                "product_id": product.id,
                "current_stock": product.current_stock,
                "requested_change": change,
            },
        )

    product.current_stock = new_balance
    movement = StockMovement(
        product_id=product.id,
        change=change,
        reason=reason,
        reference_id=reference_id,
        user_id=user_id,
        note=note.strip() if note else None,
        balance_after=new_balance,
        occurred_at=occurred_at or clock_service.get_now(db),
    )
    db.add(movement)
    db.flush()
    return movement
