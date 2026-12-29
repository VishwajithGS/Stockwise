"""Responses for demand forecasting (Phase 4). Quantities are units per day."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

DEMAND_NOTE = (
    "Forecasts are trained on the dataset's recorded sales as a proxy for demand. When the real shop "
    "was out of stock, customers could not buy, so true demand on those days is hidden and forecasts "
    "may understate it."
)


class Metrics(BaseModel):
    n: int
    actual_units: float | None = None
    wape: float | None = Field(None, description="Sum of absolute errors / sum of actual demand.")
    mae: float | None = Field(None, description="Mean absolute error, units per day.")
    bias: float | None = Field(None, description="Sum of (forecast - actual) / sum of actual. Positive = over-forecast.")
    weekly_wape: float | None = Field(None, description="WAPE of weekly totals per product (the selection metric).")


class ModelRunSummary(BaseModel):
    id: int
    trained_until: date
    objective: str | None
    age_days: int
    retrain_due_in_days: int
    model_type: str


class ForecastProductRow(BaseModel):
    product_id: int
    sku: str
    name: str
    category_name: str | None
    group: str | None
    model_name: str | None
    daily_error_std: float | None = Field(None, description="Daily forecast error spread (units), for safety stock.")
    next_7_p50: float | None
    next_30_p50: float | None


class ForecastOverview(BaseModel):
    today: date
    forecast_date: date | None
    model_run: ModelRunSummary | None
    items: list[ForecastProductRow]
    demand_note: str = DEMAND_NOTE


class HistoryPoint(BaseModel):
    day: date
    is_open: bool
    actual: float | None = Field(description="Customer demand that day (null on closed days).")


class ForecastPoint(BaseModel):
    day: date
    p10: float
    p50: float
    p90: float
    is_closed: bool


class ProductRef(BaseModel):
    id: int
    sku: str
    name: str


class ProductForecast(BaseModel):
    product: ProductRef
    today: date
    forecast_date: date | None
    horizon: int
    group: str | None
    model_name: str | None
    daily_error_std: float | None
    validation_wape: float | None
    total_p50: float = Field(description="Sum of the daily p50 over the horizon.")
    history: list[HistoryPoint]
    forecast: list[ForecastPoint]
    units: str
    demand_note: str = DEMAND_NOTE


class Driver(BaseModel):
    driver: str
    label: str
    effect: float
    text: str


class ExplanationBody(BaseModel):
    model: str
    unit: Literal["units_per_day", "percent"] | None
    base_value: float | None
    average_p50: float
    drivers: list[Driver]
    summary: str


class ForecastExplanationRead(BaseModel):
    product_id: int
    forecast_date: date | None
    horizon: int
    available: bool
    model_name: str | None
    explanation: ExplanationBody | None


class GroupPerformance(BaseModel):
    products: int
    selected: str
    reason: str
    validation: dict[str, Metrics]


class ModelPerformance(BaseModel):
    model_run: ModelRunSummary | None
    trained_until: date | None
    groups: dict[str, GroupPerformance]
    overall_validation: dict[str, Metrics]
    validation_coverage_p10_p90: float | None
    details: dict[str, Any]
    demand_note: str = DEMAND_NOTE


class AccuracyPoint(BaseModel):
    day: date
    actual: float
    p10: float
    p50: float
    p90: float


class ForecastAccuracy(BaseModel):
    lead: str
    days: int
    overall: Metrics | None
    by_group: dict[str, Metrics]
    by_model: dict[str, Metrics]
    coverage_p10_p90: float | None
    series: list[AccuracyPoint]


class EvaluationRead(BaseModel):
    available: bool
    today: date
    run_id: int | None = None
    generated_at: str | None = None
    data_end: str | None = None
    folds_total: int
    folds_visible: int = Field(description="Folds whose test window ended on or before simulated today.")
    summary: dict[str, Any] | None = None
    folds: list[dict[str, Any]] = []
    notes: list[str] = []
