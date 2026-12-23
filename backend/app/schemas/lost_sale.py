from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.core.config import settings
from app.schemas.common import ORMModel
from app.schemas.sale import ProductBrief

ESTIMATE_NOTE = (
    "Estimated: assumes the customer would have bought the full historical quantity at "
    "the historical price had the item been in stock. Sales data is a proxy for demand."
)


class LostSaleRead(ORMModel):
    id: int
    product_id: int
    product: ProductBrief
    occurred_on: date
    demand_at: datetime
    quantity: int
    unit_price: Decimal
    lost_revenue: Decimal
    invoice_no: str | None


class LostSalesTotals(BaseModel):
    lines: int
    units: int
    lost_revenue: Decimal
    currency: str = Field(default_factory=lambda: settings.CURRENCY)


class LostSalesPage(BaseModel):
    items: list[LostSaleRead]
    total: int
    page: int
    page_size: int
    totals: LostSalesTotals
    is_estimate: bool = True
    note: str = ESTIMATE_NOTE
    currency: str = Field(default_factory=lambda: settings.CURRENCY)
