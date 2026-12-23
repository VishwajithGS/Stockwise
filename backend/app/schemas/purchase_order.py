from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import settings
from app.models.enums import PurchaseOrderStatus
from app.schemas.common import ORMModel
from app.schemas.product import Money
from app.schemas.stock import MovementUser


def _currency() -> str:
    return settings.CURRENCY


class PurchaseOrderItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: int = Field(ge=1, le=1_000_000)
    unit_cost: Money | None = Field(
        default=None, description="Defaults to the product's unit cost (synthetic)."
    )


class PurchaseOrderWrite(BaseModel):
    """Create a draft, or replace a draft's supplier, notes and items."""

    model_config = ConfigDict(extra="forbid")

    supplier_id: int
    notes: str | None = Field(default=None, max_length=2000)
    items: list[PurchaseOrderItemIn] = Field(min_length=1, max_length=200)

    @field_validator("notes")
    @classmethod
    def blank_notes(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        return v or None


class PurchaseOrderAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class POProduct(ORMModel):
    id: int
    sku: str
    name: str
    current_stock: int
    is_synthetic_cost: bool


class POSupplier(ORMModel):
    id: int
    name: str
    is_synthetic: bool
    avg_lead_time_days: float
    lead_time_std_days: float


class PurchaseOrderItemRead(BaseModel):
    id: int
    product_id: int
    product: POProduct
    quantity: int
    unit_cost: Decimal
    line_total: Decimal


class PurchaseOrderEventRead(ORMModel):
    id: int
    from_status: PurchaseOrderStatus | None
    to_status: PurchaseOrderStatus
    user: MovementUser | None
    occurred_at: datetime
    note: str | None


class PurchaseOrderSummary(BaseModel):
    id: int
    number: str
    supplier: POSupplier
    status: PurchaseOrderStatus
    item_count: int
    total_units: int
    total_cost: Decimal
    currency: str = Field(default_factory=_currency)
    expected_arrival: date | None
    ordered_at: datetime | None
    delivered_at: datetime | None
    created_at: datetime


class PurchaseOrderRead(PurchaseOrderSummary):
    notes: str | None
    creator: MovementUser | None
    approver: MovementUser | None
    approved_at: datetime | None
    lead_time_days: int | None
    cancelled_at: datetime | None
    items: list[PurchaseOrderItemRead]
    events: list[PurchaseOrderEventRead]
    allowed_actions: list[str] = Field(
        description="Actions the order's status allows (roles still apply): edit, approve, "
        "mark_ordered, mark_delivered, cancel."
    )
    updated_at: datetime
