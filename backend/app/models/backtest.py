"""Tables behind strategy backtesting (Phase 6).

BacktestRun:      one backtest: its configuration, the setting each strategy chose on
                  the tuning period (with the whole grid), the test-period totals per
                  strategy and the generated summary. Its status is its job's status.
BacktestResult:   one strategy on one product over the test period: the metrics and
                  the daily series (end-of-day stock, lost units, units ordered) for
                  the inventory chart.
BacktestForecast: the walk-forward forecast cache. One row per forecast day for a
                  cache key (model settings, retrain interval, product set and data
                  fingerprint), so reruns with other costs or periods skip training.

Backtests read only historical_sales, products, suppliers, store_days and settings,
never the live timeline, so a timeline reset keeps them. Runs whose test period ends
after simulated today are hidden (the app never shows its own future).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, str_enum
from app.models.enums import BacktestStrategy

Money = Numeric(12, 2)


class BacktestRun(TimestampMixin, Base):
    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job_runs.id", ondelete="SET NULL"))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    tuning_start: Mapped[date] = mapped_column(Date, nullable=False)
    tuning_end: Mapped[date] = mapped_column(Date, nullable=False)
    test_start: Mapped[date] = mapped_column(Date, nullable=False)
    test_end: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    product_count: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    tuning: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    summary_text: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # wall clock


class BacktestResult(Base):
    __tablename__ = "backtest_results"
    __table_args__ = (UniqueConstraint("run_id", "strategy", "product_id", name="uq_backtest_results_run_strategy_product"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("backtest_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    strategy: Mapped[BacktestStrategy] = mapped_column(str_enum(BacktestStrategy, "backtest_strategy"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    starting_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    units_demanded: Mapped[int] = mapped_column(Integer, nullable=False)
    units_sold: Mapped[int] = mapped_column(Integer, nullable=False)
    units_lost: Mapped[int] = mapped_column(Integer, nullable=False)
    fill_rate: Mapped[float | None] = mapped_column(Float)
    stockout_days: Mapped[int] = mapped_column(Integer, nullable=False)
    revenue: Mapped[Decimal] = mapped_column(Money, nullable=False)
    lost_revenue: Mapped[Decimal] = mapped_column(Money, nullable=False)
    lost_margin: Mapped[Decimal] = mapped_column(Money, nullable=False)
    avg_inventory_units: Mapped[float] = mapped_column(Float, nullable=False)
    avg_inventory_value: Mapped[Decimal] = mapped_column(Money, nullable=False)
    holding_cost: Mapped[Decimal] = mapped_column(Money, nullable=False)
    orders: Mapped[int] = mapped_column(Integer, nullable=False)
    units_ordered: Mapped[int] = mapped_column(Integer, nullable=False)
    ordering_cost: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Money, nullable=False)
    service_level_achieved: Mapped[float | None] = mapped_column(Float)
    stock_series: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    lost_series: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    ordered_series: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)


class BacktestForecast(Base):
    __tablename__ = "backtest_forecasts"
    __table_args__ = (UniqueConstraint("cache_key", "forecast_day", name="uq_backtest_forecasts_key_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False)
    forecast_day: Mapped[date] = mapped_column(Date, nullable=False)
    model_cutoff: Mapped[date] = mapped_column(Date, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
