"""Requests and responses for strategy backtesting (Phase 6). Money is in the business currency (GBP in simulation)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.job import JobRead

StrategyKey = Literal["FIXED_THRESHOLD", "MA_ORDER_UP_TO", "ML_ORDER_UP_TO"]


class BacktestCreate(BaseModel):
    """Every field is optional: missing periods and costs take the defaults
    (GET /backtests/defaults). Products must be forecast products (default: all)."""

    model_config = ConfigDict(extra="forbid")

    product_ids: list[int] | None = Field(None, min_length=1, max_length=500)
    tuning_start: date | None = None
    tuning_end: date | None = None
    test_start: date | None = None
    test_end: date | None = None
    ordering_cost: Decimal | None = Field(None, ge=0, le=10_000, decimal_places=2)
    holding_cost_rate: Decimal | None = Field(None, ge=0, le=1)
    retrain_every_days: Literal[7, 28] = 7


class ProductOption(BaseModel):
    id: int
    sku: str
    name: str


class BacktestPeriods(BaseModel):
    tuning_start: date
    tuning_end: date
    test_start: date
    test_end: date


class BacktestDefaults(BaseModel):
    available: bool
    reason: str | None
    today: date
    earliest_start: date | None
    latest_end: date | None
    periods: BacktestPeriods | None
    min_tuning_days: int
    min_test_days: int
    ordering_cost: Decimal
    ordering_cost_is_synthetic: bool
    holding_cost_rate: Decimal
    holding_cost_is_synthetic: bool
    retrain_choices: list[int]
    default_retrain_every_days: int
    products: list[ProductOption]
    active_job: JobRead | None
    currency: str


class BacktestRunSummary(BaseModel):
    id: int
    status: str
    job: JobRead | None
    created_at: datetime
    finished_at: datetime | None
    tuning_start: date
    tuning_end: date
    test_start: date
    test_end: date
    product_count: int
    retrain_every_days: int | None
    ordering_cost: str | None
    holding_cost_rate: str | None
    best_strategy: StrategyKey | None
    error: str | None


class BacktestList(BaseModel):
    items: list[BacktestRunSummary]
    hidden_future_runs: int = Field(description="Runs whose test period ends after simulated today (not shown).")
    active_job: JobRead | None


class StrategyLabel(BaseModel):
    key: StrategyKey
    label: str


class BacktestRunDetail(BacktestRunSummary):
    config: dict[str, Any]
    tuning: dict[str, Any] | None
    summary: dict[str, Any] | None
    summary_text: str | None
    details: dict[str, Any]
    strategies: list[StrategyLabel]
    assumptions: list[str]
    demand_note: str
    currency: str


class StrategyMetrics(BaseModel):
    units_demanded: int
    units_sold: int
    units_lost: int
    fill_rate: float | None
    stockout_days: int
    revenue: Decimal
    lost_revenue: Decimal
    lost_margin: Decimal
    avg_inventory_units: float
    avg_inventory_value: Decimal
    holding_cost: Decimal
    orders: int
    units_ordered: int
    ordering_cost: Decimal
    total_cost: Decimal
    service_level_achieved: float | None
    starting_stock: int


class BacktestProductRow(BaseModel):
    product_id: int
    sku: str
    name: str
    metrics: dict[StrategyKey, StrategyMetrics]
    ml_saving_vs_ma: float = Field(description="Moving-average total cost minus ML total cost. Positive: ML cost less.")
    ml_saving_vs_fixed: float
    best_strategy: StrategyKey


class BacktestProductTable(BaseModel):
    run_id: int
    items: list[BacktestProductRow]
    currency: str


class StrategySeries(BaseModel):
    stock: list[int]
    lost: list[int]
    ordered: list[int]
    stockout_days: int
    total_cost: Decimal


class BacktestSeries(BaseModel):
    run_id: int
    product_id: int
    sku: str | None
    name: str | None
    days: list[date]
    strategies: dict[StrategyKey, StrategySeries]


class BacktestStarted(BaseModel):
    run: BacktestRunSummary
    job: JobRead
