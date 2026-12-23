from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import require_manager, require_owner
from app.core.db import get_db
from app.models.enums import PurchaseOrderStatus
from app.models.user import User
from app.schemas.common import Page, PageParams
from app.schemas.purchase_order import (
    PurchaseOrderAction,
    PurchaseOrderRead,
    PurchaseOrderSummary,
    PurchaseOrderWrite,
)
from app.services import purchase_order_service as po_service

router = APIRouter(prefix="/purchase-orders", tags=["purchase orders"])

NO_BODY = Body(default_factory=PurchaseOrderAction)


@router.get("", response_model=Page[PurchaseOrderSummary], dependencies=[Depends(require_manager)])
def list_purchase_orders(
    status_: PurchaseOrderStatus | None = Query(None, alias="status"),
    supplier_id: int | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return po_service.list_purchase_orders(
        db, status=status_, supplier_id=supplier_id, params=PageParams(page=page, page_size=page_size)
    )


@router.post("", response_model=PurchaseOrderRead, status_code=status.HTTP_201_CREATED)
def create_purchase_order(
    data: PurchaseOrderWrite, db: Session = Depends(get_db), user: User = Depends(require_manager)
):
    """Create a DRAFT order. Every product must be supplied by the chosen supplier."""
    return po_service.create_purchase_order(db, data, user)


@router.get("/{po_id}", response_model=PurchaseOrderRead, dependencies=[Depends(require_manager)])
def get_purchase_order(po_id: int, db: Session = Depends(get_db)):
    return po_service.get_purchase_order(db, po_id)


@router.put("/{po_id}", response_model=PurchaseOrderRead)
def update_purchase_order(
    po_id: int, data: PurchaseOrderWrite, db: Session = Depends(get_db), user: User = Depends(require_manager)
):
    """Replace a DRAFT order's supplier, notes and items."""
    return po_service.update_purchase_order(db, po_id, data, user)


@router.post("/{po_id}/approve", response_model=PurchaseOrderRead)
def approve(
    po_id: int, data: PurchaseOrderAction = NO_BODY, db: Session = Depends(get_db), user: User = Depends(require_owner)
):
    """DRAFT -> APPROVED (OWNER only)."""
    return po_service.approve(db, po_id, user, data.note)


@router.post("/{po_id}/mark-ordered", response_model=PurchaseOrderRead)
def mark_ordered(
    po_id: int, data: PurchaseOrderAction = NO_BODY, db: Session = Depends(get_db), user: User = Depends(require_manager)
):
    """APPROVED -> ORDERED. Sets expected_arrival = today + the supplier's lead time (with variation)."""
    return po_service.mark_ordered(db, po_id, user, data.note)


@router.post("/{po_id}/mark-delivered", response_model=PurchaseOrderRead)
def mark_delivered(
    po_id: int, data: PurchaseOrderAction = NO_BODY, db: Session = Depends(get_db), user: User = Depends(require_manager)
):
    """ORDERED -> DELIVERED now (adds the stock). The replay engine does this on the arrival day."""
    return po_service.mark_delivered(db, po_id, user, data.note)


@router.post("/{po_id}/cancel", response_model=PurchaseOrderRead)
def cancel(
    po_id: int, data: PurchaseOrderAction = NO_BODY, db: Session = Depends(get_db), user: User = Depends(require_manager)
):
    """DRAFT, APPROVED or ORDERED -> CANCELLED."""
    return po_service.cancel(db, po_id, user, data.note)
