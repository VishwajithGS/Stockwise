"""Schemas for the decision engines, alerts and the what-if simulator (Phase 5).

Recommendation `details` keep the full formula breakdown as JSON (see
services/decision_service.py); its shape depends on the recommendation type and is
documented in docs/PROJECT_GUIDE.md. Money is in the business currency (GBP in simulation); anything built on unit costs is
synthetic and says so (`is_synthetic_cost`, `unit_cost_is_synthetic`).
"""

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import AlertSeverity, AlertType, RecommendationStatus, RecommendationType
from app.schemas.job import JobRead
from app.schemas.purchase_order import PurchaseOrderRead

# ---------- recommendations ----------


class RecProduct(BaseModel):
    id: int
    sku: str
    name: str
    current_stock: int
    is_forecast_product: bool


class Ref(BaseModel):
    id: int
    name: str


class RecommendationRead(BaseModel):
    id: int
    type: RecommendationType
    status: RecommendationStatus
    created_for_date: date
    product: RecProduct
    supplier: Ref | None
    priority: float = Field(description="Sort key: stockout probability, or value tied up for dead stock.")
    value: float = Field(description="Money: order value, expected lost revenue or value tied up (at unit cost, synthetic in simulation).")
    details: dict[str, Any]
    explanation: str
    purchase_order_id: int | None


class SupplierCount(BaseModel):
    id: int
    name: str
    count: int
    value: float


class DecisionStatus(BaseModel):
    today: date
    computed_for: date | None = Field(description="The day the open recommendations were computed for.")
    is_stale: bool = Field(description="True when they were computed for an earlier day than today.")
    counts: dict[str, int]
    last_run: JobRead | None


class RecommendationList(DecisionStatus):
    items: list[RecommendationRead]
    total: int
    page: int
    page_size: int
    by_supplier: list[SupplierCount]


class RecalculateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_level: float = Field(ge=0.5, le=0.999, description="Target chance of not running out, 0.5–0.999.")


class RecalculateRead(BaseModel):
    recommendation_id: int
    service_level: float
    breakdown: dict[str, Any]
    order_value: float
    explanation: str


class CreatePOItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommendation_id: int
    quantity: int | None = Field(None, ge=1, le=1_000_000, description="Leave out to use the suggested quantity.")


class CreatePORequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[CreatePOItem] = Field(min_length=1, max_length=5000)


class CreatePOResult(BaseModel):
    purchase_orders: list[PurchaseOrderRead]
    recommendations: int


class ProductDecision(BaseModel):
    product_id: int
    today: date
    is_active: bool
    health_status: str | None
    days_of_cover_open_days: float | None
    demand_source: str | None = Field(description="forecast or moving_average.")
    reorder: dict[str, Any] | None
    risk: dict[str, Any] | None
    dead: dict[str, Any] | None
    open_recommendations: list[RecommendationRead]


# ---------- alerts ----------


class AlertProduct(BaseModel):
    id: int
    sku: str
    name: str


class AlertRead(BaseModel):
    id: int
    type: AlertType
    severity: AlertSeverity
    message: str
    details: dict[str, Any] | None
    is_read: bool
    created_for_date: date
    last_seen_on: date
    resolved_on: date | None
    product: AlertProduct | None
    supplier: Ref | None
    purchase_order_id: int | None


class AlertList(BaseModel):
    items: list[AlertRead]
    total: int
    page: int
    page_size: int
    unread: int


class UnreadCount(BaseModel):
    unread: int


class AlertReadResult(BaseModel):
    id: int
    is_read: bool
    unread: int


# ---------- what-if ----------


class WhatIfProduct(BaseModel):
    id: int
    sku: str
    name: str
    is_forecast_product: bool | None = None


class DemandInfo(BaseModel):
    source: str
    group: str | None
    model_name: str | None
    forecast_date: date | None
    avg_daily: float
    error_correlation: float


class WhatIfDefaults(BaseModel):
    product: WhatIfProduct
    today: date
    current_stock: int
    on_order: int
    lead_time_days: int
    lead_time_from_supplier: bool
    supplier_name: str | None
    unit_cost: float
    unit_cost_is_synthetic: bool
    unit_price: float
    holding_cost_rate: float
    period_days: int
    min_period_days: int
    max_period_days: int
    quantities: list[int]
    reorder_quantity: int | None
    scenarios: dict[str, int] = Field(description="Demand change per scenario, in %.")
    samples: int
    demand: DemandInfo
    currency: str = Field(description="Currency of every money value (GBP in simulation).")


class WhatIfRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: int
    quantities: list[Annotated[int, Field(ge=0, le=1_000_000)]] = Field(
        min_length=1, max_length=4, description="Up to 4 order quantities to compare."
    )
    period_days: int = Field(14, ge=7, le=30)
    scenario: Literal["pessimistic", "expected", "optimistic", "custom"] = "expected"
    custom_pct: float | None = Field(None, ge=-90, le=300, description="Demand change in % for the custom scenario.")
    lead_time_days: int | None = Field(None, ge=0, le=60, description="Leave out for the supplier's lead time.")
    unit_cost: float | None = Field(None, ge=0, le=100_000)
    unit_price: float | None = Field(None, gt=0, le=100_000)
    holding_cost_rate: float | None = Field(None, ge=0, le=2, description="Per year, e.g. 0.2 = 20%.")


class Summary(BaseModel):
    mean: float
    p10: float
    p90: float


class WhatIfOption(BaseModel):
    label: str
    is_newsvendor: bool
    quantity: int
    arrives_in_period: bool
    revenue: Summary
    gross_profit: Summary
    stockout_probability: float
    expected_lost_units: float
    expected_sold_units: float
    expected_leftover_units: float
    holding_cost: float
    capital_invested: float
    fill_rate: float
    profit_histogram: list[float] = Field(description="Share of paths in each bin of histogram_edges.")


class Newsvendor(BaseModel):
    critical_ratio: float
    target_stock: float
    order_quantity: int
    underage_cost: float
    overage_cost: float
    available_stock: float


class WhatIfResult(BaseModel):
    product: WhatIfProduct
    today: date
    inputs: dict[str, Any]
    demand: DemandInfo
    samples: int
    days: int
    demand_total: Summary
    newsvendor: Newsvendor
    histogram_edges: list[float]
    options: list[WhatIfOption]
    assumptions: list[str]
    currency: str = Field(description="Currency of every money value (GBP in simulation).")
    seed: int
