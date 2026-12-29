"""Purchase orders: drafts, the status workflow and on-order quantities.

    DRAFT -> APPROVED -> ORDERED -> DELIVERED, and any non-final status -> CANCELLED.

Roles are checked in the routes (approve is OWNER only). Marking an order as
ordered sets two dates: expected_arrival, the supplier's promise (today + its
average lead time, rounded up), and the hidden actual_arrival (today + a lead time
drawn from the supplier's synthetic mean and spread, seeded by the order id, so the
same order always gets the same date). The replay delivers on actual_arrival, so an
order can be late; actual_arrival is never shown before delivery.
Deliveries happen in the replay engine on the arrival day, or manually here.
"""

import math
from datetime import timedelta
from decimal import Decimal

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models.enums import MovementReason, PurchaseOrderStatus as S
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder, PurchaseOrderEvent, PurchaseOrderItem
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.common import Page, PageParams
from app.schemas.purchase_order import (
    POProduct,
    POSupplier,
    PurchaseOrderEventRead,
    PurchaseOrderItemRead,
    PurchaseOrderRead,
    PurchaseOrderSummary,
    PurchaseOrderWrite,
)
from app.schemas.stock import MovementUser
from app.services import clock_service, inventory_service
from app.services.inventory_service import StockChange

TRANSITIONS: dict[S, set[S]] = {
    S.DRAFT: {S.APPROVED, S.CANCELLED},
    S.APPROVED: {S.ORDERED, S.CANCELLED},
    S.ORDERED: {S.DELIVERED, S.CANCELLED},
    S.DELIVERED: set(),
    S.CANCELLED: set(),
}
ACTIONS: dict[S, list[str]] = {
    S.DRAFT: ["edit", "approve", "cancel"],
    S.APPROVED: ["mark_ordered", "cancel"],
    S.ORDERED: ["mark_delivered", "cancel"],
    S.DELIVERED: [],
    S.CANCELLED: [],
}
# Orders that are committed but not yet received count as "on order".
ON_ORDER_STATUSES = (S.APPROVED, S.ORDERED)


# ---------- reading ----------


def _query():
    return select(PurchaseOrder).options(
        selectinload(PurchaseOrder.supplier),
        selectinload(PurchaseOrder.items).selectinload(PurchaseOrderItem.product),
        selectinload(PurchaseOrder.events).selectinload(PurchaseOrderEvent.user),
        selectinload(PurchaseOrder.creator),
        selectinload(PurchaseOrder.approver),
    )


def _load(db: Session, po_id: int, *, lock: bool = False) -> PurchaseOrder:
    query = _query().where(PurchaseOrder.id == po_id).execution_options(populate_existing=True)
    if lock:
        query = query.with_for_update(of=PurchaseOrder)
    po = db.scalar(query)
    if po is None:
        raise NotFoundError("Purchase order not found.")
    return po


def _line_total(item: PurchaseOrderItem) -> Decimal:
    return (item.unit_cost * item.quantity).quantize(Decimal("0.01"))


def _summary_fields(po: PurchaseOrder) -> dict:
    return {
        "id": po.id,
        "number": po.number,
        "supplier": POSupplier.model_validate(po.supplier),
        "status": po.status,
        "item_count": len(po.items),
        "total_units": sum(i.quantity for i in po.items),
        "total_cost": sum((_line_total(i) for i in po.items), Decimal("0.00")),
        "expected_arrival": po.expected_arrival,
        "ordered_at": po.ordered_at,
        "delivered_at": po.delivered_at,
        "created_at": po.created_at,
    }


def to_read(po: PurchaseOrder) -> PurchaseOrderRead:
    return PurchaseOrderRead(
        **_summary_fields(po),
        notes=po.notes,
        creator=MovementUser.model_validate(po.creator) if po.creator else None,
        approver=MovementUser.model_validate(po.approver) if po.approver else None,
        approved_at=po.approved_at,
        lead_time_days=po.lead_time_days,
        cancelled_at=po.cancelled_at,
        items=[
            PurchaseOrderItemRead(
                id=i.id,
                product_id=i.product_id,
                product=POProduct.model_validate(i.product),
                quantity=i.quantity,
                unit_cost=i.unit_cost,
                line_total=_line_total(i),
            )
            for i in po.items
        ],
        events=[PurchaseOrderEventRead.model_validate(e) for e in po.events],
        allowed_actions=ACTIONS[po.status],
        updated_at=po.updated_at,
    )


def get_purchase_order(db: Session, po_id: int) -> PurchaseOrderRead:
    return to_read(_load(db, po_id))


def list_purchase_orders(
    db: Session, *, status: S | None, supplier_id: int | None, params: PageParams
) -> Page[PurchaseOrderSummary]:
    query = select(PurchaseOrder)
    if status is not None:
        query = query.where(PurchaseOrder.status == status)
    if supplier_id is not None:
        query = query.where(PurchaseOrder.supplier_id == supplier_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    orders = db.scalars(
        query.options(
            selectinload(PurchaseOrder.supplier),
            selectinload(PurchaseOrder.items),
        )
        .order_by(PurchaseOrder.id.desc())
        .offset(params.offset)
        .limit(params.page_size)
    ).all()
    return Page(
        items=[PurchaseOrderSummary(**_summary_fields(po)) for po in orders],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


def on_order_by_product(db: Session, product_ids: list[int] | None = None) -> dict[int, int]:
    """Units on APPROVED or ORDERED purchase orders, per product."""
    query = (
        select(PurchaseOrderItem.product_id, func.sum(PurchaseOrderItem.quantity))
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
        .where(PurchaseOrder.status.in_(ON_ORDER_STATUSES))
        .group_by(PurchaseOrderItem.product_id)
    )
    if product_ids is not None:
        if not product_ids:
            return {}
        query = query.where(PurchaseOrderItem.product_id.in_(product_ids))
    return {pid: int(qty) for pid, qty in db.execute(query).all()}


# ---------- drafts ----------


def _validated_items(db: Session, data: PurchaseOrderWrite) -> list[tuple[Product, int, Decimal]]:
    supplier = db.get(Supplier, data.supplier_id)
    if supplier is None:
        raise NotFoundError("Supplier not found.")
    ids = [item.product_id for item in data.items]
    if len(set(ids)) != len(ids):
        raise BadRequestError(
            "Each product can appear only once on a purchase order.", code="duplicate_product"
        )
    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(ids)))}
    missing = [i for i in ids if i not in products]
    if missing:
        raise NotFoundError("Product not found.", details={"product_ids": missing})
    wrong_supplier = [products[i].sku for i in ids if products[i].supplier_id != supplier.id]
    if wrong_supplier:
        raise BadRequestError(
            f"Some products are not supplied by {supplier.name}.",
            code="product_supplier_mismatch",
            details={"skus": wrong_supplier, "supplier_id": supplier.id},
        )
    inactive = [products[i].sku for i in ids if not products[i].is_active]
    if inactive:
        raise BadRequestError(
            "Inactive products cannot be ordered.", code="product_inactive", details={"skus": inactive}
        )
    return [
        (
            products[item.product_id],
            item.quantity,
            item.unit_cost if item.unit_cost is not None else products[item.product_id].unit_cost,
        )
        for item in data.items
    ]


def _event(po: PurchaseOrder, from_status: S | None, to_status: S, user: User | None, note: str | None, db: Session):
    po.events.append(
        PurchaseOrderEvent(
            from_status=from_status,
            to_status=to_status,
            user_id=user.id if user else None,
            occurred_at=clock_service.get_now(db),
            note=note,
        )
    )


def add_draft(db: Session, data: PurchaseOrderWrite, user: User, note: str = "Created") -> PurchaseOrder:
    """Validate and add a DRAFT order without committing (callers that create several
    orders in one transaction, such as recommendations, commit once at the end)."""
    lines = _validated_items(db, data)
    po = PurchaseOrder(
        supplier_id=data.supplier_id, status=S.DRAFT, notes=data.notes, created_by=user.id
    )
    po.items = [PurchaseOrderItem(product_id=p.id, quantity=q, unit_cost=c) for p, q, c in lines]
    po.events = []
    _event(po, None, S.DRAFT, user, note, db)
    db.add(po)
    db.flush()
    return po


def create_purchase_order(db: Session, data: PurchaseOrderWrite, user: User) -> PurchaseOrderRead:
    po = add_draft(db, data, user)
    db.commit()
    return get_purchase_order(db, po.id)


def update_purchase_order(
    db: Session, po_id: int, data: PurchaseOrderWrite, user: User
) -> PurchaseOrderRead:
    po = _load(db, po_id, lock=True)
    if po.status != S.DRAFT:
        raise ConflictError(
            f"Only draft orders can be edited; this one is {po.status.value}.", code="not_editable"
        )
    lines = _validated_items(db, data)
    po.supplier_id = data.supplier_id
    po.notes = data.notes
    po.items.clear()
    db.flush()  # delete old items before inserting new ones (unique po + product)
    po.items.extend(PurchaseOrderItem(product_id=p.id, quantity=q, unit_cost=c) for p, q, c in lines)
    db.commit()
    return get_purchase_order(db, po.id)


# ---------- status changes ----------


def promised_lead_time(mean: float) -> int:
    """The lead time a supplier quotes: its average, rounded up to whole days."""
    return max(1, math.ceil(mean))


def draw_lead_time(po_id: int, mean: float, std: float) -> int:
    """Actual lead time in days: max(1, round(Normal(mean, std))), seeded by the order id."""
    rng = np.random.default_rng([settings.SYNTHETIC_SEED, po_id])
    return max(1, int(round(rng.normal(mean, max(std, 0.0)))))


def _transition(db: Session, po_id: int, to_status: S, user: User, note: str | None) -> PurchaseOrder:
    clock_service.require_clock_idle(db)
    po = _load(db, po_id, lock=True)
    if to_status not in TRANSITIONS[po.status]:
        raise ConflictError(
            f"A {po.status.value} order cannot be moved to {to_status.value}.",
            code="invalid_transition",
            details={
                "from": po.status.value,
                "to": to_status.value,
                "allowed": sorted(s.value for s in TRANSITIONS[po.status]),
            },
        )
    now = clock_service.get_now(db)
    from_status = po.status

    if to_status == S.APPROVED:
        po.approved_by, po.approved_at = user.id, now
    elif to_status == S.ORDERED:
        promised = promised_lead_time(po.supplier.avg_lead_time_days)
        actual = draw_lead_time(po.id, po.supplier.avg_lead_time_days, po.supplier.lead_time_std_days)
        today = clock_service.get_today(db)
        po.ordered_at = now
        po.lead_time_days = promised
        po.expected_arrival = today + timedelta(days=promised)
        # The hidden real arrival exists only in simulation (the replay delivers on it).
        # A live order arrives when someone marks it delivered.
        po.actual_arrival = None if clock_service.is_live(db) else today + timedelta(days=actual)
        note = note or f"Supplier promised delivery in {promised} day(s), on {po.expected_arrival.isoformat()}"
    elif to_status == S.DELIVERED:
        inventory_service.apply_stock_changes(
            db,
            [
                StockChange(
                    product_id=item.product_id,
                    change=item.quantity,
                    reason=MovementReason.DELIVERY,
                    reference_id=po.number,
                    user_id=user.id,
                    note="Received (marked delivered)",
                    occurred_at=now,
                )
                for item in po.items
            ],
        )
        po.delivered_at = now
    elif to_status == S.CANCELLED:
        po.cancelled_at = now

    po.status = to_status
    _event(po, from_status, to_status, user, note, db)
    db.commit()
    return po


def approve(db: Session, po_id: int, user: User, note: str | None = None) -> PurchaseOrderRead:
    return get_purchase_order(db, _transition(db, po_id, S.APPROVED, user, note).id)


def mark_ordered(db: Session, po_id: int, user: User, note: str | None = None) -> PurchaseOrderRead:
    return get_purchase_order(db, _transition(db, po_id, S.ORDERED, user, note).id)


def mark_delivered(db: Session, po_id: int, user: User, note: str | None = None) -> PurchaseOrderRead:
    return get_purchase_order(db, _transition(db, po_id, S.DELIVERED, user, note).id)


def cancel(db: Session, po_id: int, user: User, note: str | None = None) -> PurchaseOrderRead:
    return get_purchase_order(db, _transition(db, po_id, S.CANCELLED, user, note).id)
