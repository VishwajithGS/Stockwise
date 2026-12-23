from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.core.config import settings
from app.models.enums import SaleSource
from app.schemas.common import ORMModel


def _currency() -> str:
    return settings.CURRENCY


class ProductBrief(ORMModel):
    id: int
    sku: str
    name: str


class SaleRead(ORMModel):
    id: int
    product_id: int
    product: ProductBrief
    quantity: int
    unit_price: Decimal
    invoice_no: str | None
    sold_at: datetime
    source: SaleSource
    user_id: int | None

    @computed_field
    @property
    def line_total(self) -> Decimal:
        return (self.unit_price * self.quantity).quantize(Decimal("0.01"))


class SalesTotals(BaseModel):
    lines: int
    units: int
    revenue: Decimal
    currency: str = Field(default_factory=_currency)


class SalesPage(BaseModel):
    items: list[SaleRead]
    total: int
    page: int
    page_size: int
    totals: SalesTotals
    currency: str = Field(default_factory=_currency)


# ---------- manual sales ----------


class ManualSaleLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: int = Field(ge=1, le=100_000)


class ManualSaleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lines: list[ManualSaleLine] = Field(min_length=1, max_length=50)


class ManualSaleResult(BaseModel):
    invoice_no: str
    sold_at: datetime
    lines: list[SaleRead]
    total_units: int
    total_revenue: Decimal
    currency: str = Field(default_factory=_currency)


# ---------- CSV import ----------


class ImportRow(BaseModel):
    row: int = Field(description="Line number in the CSV file (the header is line 1).")
    invoice: str | None
    stock_code: str | None
    product_id: int | None = None
    product_name: str | None = None
    quantity: int | None
    unit_price: Decimal | None
    sold_at: datetime | None


class ImportSkippedRow(ImportRow):
    reason: str = Field(description="Machine-readable reason, e.g. cancelled_invoices.")
    message: str


class ImportReport(BaseModel):
    total_rows: int
    valid_rows: int
    skipped_rows: int
    units: int
    revenue: Decimal
    skipped_by_reason: dict[str, int]
    valid: list[ImportRow] = Field(description="Valid rows (at most the first 200).")
    skipped: list[ImportSkippedRow] = Field(description="Skipped rows (at most the first 500).")
    date_from: date
    date_to: date
    currency: str = Field(default_factory=_currency)


class ImportResult(ImportReport):
    imported_rows: int
