"""Analytics responses. Money is in the business currency (GBP in simulation; Decimal, 2 places). Ratios are fractions
(0.25 = 25%). Figures built on unit costs are synthetic and flagged."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.core import business
from app.services.inventory_health import HealthStatus


def _currency() -> str:
    return business.currency()


class PeriodRead(BaseModel):
    date_from: date
    date_to: date = Field(description="Clamped to simulated today.")
    days: int
    open_days: int | None = None


# ---------- sales ----------


class SalesTotalsRead(BaseModel):
    lines: int
    units: int
    revenue: Decimal
    invoices: int


class SalesTotalsWithAverage(SalesTotalsRead):
    avg_revenue_per_open_day: Decimal | None


class SalesGrowth(BaseModel):
    revenue: float | None = Field(description="Change vs the previous period (0.1 = +10%); null without a base.")
    units: float | None
    invoices: float | None


class SalesPoint(BaseModel):
    period_start: date
    revenue: Decimal
    units: int
    invoices: int
    open_days: int
    days: int


class TopProduct(BaseModel):
    id: int
    sku: str
    name: str
    units: int
    revenue: Decimal
    share: float | None


class TopCategory(BaseModel):
    id: int | None
    name: str
    units: int
    revenue: Decimal
    share: float | None


class SalesAnalytics(BaseModel):
    period: PeriodRead
    previous_period: PeriodRead
    today: date
    granularity: str
    totals: SalesTotalsWithAverage
    previous_totals: SalesTotalsRead
    growth: SalesGrowth
    series: list[SalesPoint]
    top_products: list[TopProduct]
    top_categories: list[TopCategory]
    currency: str = Field(default_factory=_currency)


# ---------- financial ----------


class SlowMovingRead(BaseModel):
    as_of: date
    products: int
    units: int
    value: Decimal = Field(description="Stock value at cost of DEAD + OVERSTOCKED products (synthetic costs).")
    dead_value: Decimal
    overstocked_value: Decimal


class FinancialAnalytics(BaseModel):
    period: PeriodRead
    today: date
    revenue: Decimal
    units: int
    cogs: Decimal = Field(description="Units sold x synthetic unit cost.")
    gross_profit: Decimal
    gross_margin: float | None
    inventory_value: Decimal | None = Field(
        description="Stock at cost at the end of the period; null when that is before the timeline started."
    )
    inventory_value_date: date | None
    avg_inventory_value: Decimal | None
    stock_days_covered: int = Field(description="Timeline days of the period with known stock levels.")
    holding_cost_rate: Decimal
    holding_cost_period: Decimal | None = Field(
        description="Daily inventory value x rate / 365, summed over the timeline days of the period."
    )
    holding_cost_annual: Decimal | None = Field(description="Inventory value at period end x rate.")
    slow_moving: SlowMovingRead
    lost_units: int
    lost_revenue: Decimal = Field(description="Estimated: unfilled quantity x dataset price.")
    costs_are_synthetic: bool
    holding_cost_is_synthetic: bool
    currency: str = Field(default_factory=_currency)


# ---------- inventory health ----------


class HealthRow(BaseModel):
    product_id: int
    sku: str
    name: str
    category_id: int | None
    category_name: str | None
    current_stock: int
    unit_cost: Decimal
    stock_value: Decimal
    is_synthetic_cost: bool
    units_sold_recent: int
    avg_daily_sales: float = Field(description="Units per open day over the recent window.")
    days_of_cover: float | None = Field(description="Open days of stock at the recent sales rate.")
    sell_through: float | None
    turnover: float | None = Field(description="Annualised; null with under 14 timeline days or no stock.")
    stockout_days: int
    demand_dead_window: int
    reorder_horizon_days: float
    status: HealthStatus


class HealthSummary(BaseModel):
    status: HealthStatus
    products: int
    units: int
    stock_value: Decimal


class HealthWindows(BaseModel):
    as_of: date
    timeline_start: date
    recent_start: date
    recent_open_days: int
    dead_start: date
    dead_open_days: int
    turnover_start: date
    turnover_days: int


class InventoryHealthPage(BaseModel):
    items: list[HealthRow]
    total: int
    page: int
    page_size: int
    summary: list[HealthSummary]
    windows: HealthWindows
    thresholds: dict
    currency: str = Field(default_factory=_currency)


# ---------- seasonality ----------


class HeatmapCell(BaseModel):
    weekday: int = Field(description="ISO weekday: 1 = Monday ... 7 = Sunday.")
    month: int
    revenue: Decimal
    units: int
    open_days: int
    days: int
    revenue_per_open_day: Decimal | None = Field(description="Null when the shop was never open in this cell.")


class MonthPoint(BaseModel):
    year: int
    month: int
    revenue: Decimal
    units: int
    open_days: int
    days: int
    revenue_per_open_day: Decimal | None


class YearPeak(BaseModel):
    year: int
    complete: bool = Field(description="True when the period covers the whole year.")
    revenue: Decimal
    pre_christmas_revenue: Decimal
    pre_christmas_share: float | None


class SeasonalityAnalytics(BaseModel):
    period: PeriodRead
    today: date
    heatmap: list[HeatmapCell]
    monthly: list[MonthPoint]
    years: list[YearPeak]
    pre_christmas_months: list[int]
    peak_month: int | None
    currency: str = Field(default_factory=_currency)
