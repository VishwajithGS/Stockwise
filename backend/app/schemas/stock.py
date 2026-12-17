from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from app.models.enums import MovementReason
from app.schemas.common import ORMModel
from app.schemas.product import ProductRead


class StockAdjustmentCreate(BaseModel):
    change: int = Field(description="Positive to add stock, negative to remove it.")
    note: str = Field(min_length=3, max_length=500, description="Why the stock is being adjusted.")

    @field_validator("change")
    @classmethod
    def non_zero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("Change cannot be zero.")
        return v

    @field_validator("note")
    @classmethod
    def strip_note(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("Please give a reason of at least 3 characters.")
        return v


class MovementUser(ORMModel):
    id: int
    name: str


class StockMovementRead(ORMModel):
    id: int
    product_id: int
    change: int
    reason: MovementReason
    reference_id: str | None
    user_id: int | None
    user: MovementUser | None
    note: str | None
    balance_after: int
    occurred_at: datetime
    created_at: datetime


class StockAdjustmentResult(BaseModel):
    product: ProductRead
    movement: StockMovementRead


class ClockRead(BaseModel):
    today: date
    is_default: bool = Field(description="True when no simulation date has been set yet.")
