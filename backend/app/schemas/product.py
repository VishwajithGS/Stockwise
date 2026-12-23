from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import settings
from app.schemas.category import CategoryRead
from app.schemas.common import ORMModel
from app.schemas.supplier import SupplierSummary

Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class ProductStatus(str, Enum):
    active = "active"
    inactive = "inactive"
    all = "all"


class ProductCreate(BaseModel):
    # Unknown fields (e.g. current_stock) are rejected, not silently ignored.
    model_config = ConfigDict(extra="forbid")

    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    category_id: int | None = None
    supplier_id: int | None = None
    unit_price: Money
    unit_cost: Money
    service_level: float = Field(0.95, gt=0, lt=1)
    review_period_days: int = Field(7, ge=1, le=365)
    is_synthetic_cost: bool = False
    # Recorded as an INITIAL stock movement, never written to current_stock directly.
    initial_stock: int = Field(0, ge=0)

    @field_validator("sku", "name")
    @classmethod
    def strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("This field is required.")
        return v


class ProductUpdate(BaseModel):
    """current_stock is deliberately absent: use a stock adjustment instead."""

    model_config = ConfigDict(extra="forbid")

    sku: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    category_id: int | None = None
    supplier_id: int | None = None
    unit_price: Money | None = None
    unit_cost: Money | None = None
    service_level: float | None = Field(default=None, gt=0, lt=1)
    review_period_days: int | None = Field(default=None, ge=1, le=365)
    is_synthetic_cost: bool | None = None

    @field_validator("sku", "name")
    @classmethod
    def strip(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("This field cannot be blank.")
        return v


class ProductRead(ORMModel):
    id: int
    sku: str
    name: str
    category_id: int | None
    category: CategoryRead | None
    supplier_id: int | None
    supplier: SupplierSummary | None
    unit_price: Decimal
    unit_cost: Decimal
    currency: str = Field(default_factory=lambda: settings.CURRENCY)
    current_stock: int
    service_level: float
    review_period_days: int
    is_active: bool
    is_synthetic_cost: bool
    is_forecast_product: bool
    on_order: int = Field(
        default=0, description="Units on APPROVED or ORDERED purchase orders."
    )
    created_at: datetime
    updated_at: datetime
