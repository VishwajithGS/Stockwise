"""Tables behind demand forecasting (Phase 4).

ModelRun:             one trained forecasting model (TRAINING, belongs to a timeline) or one
                      offline evaluation report (EVALUATION, python -m app.ml.evaluate).
Forecast:             a daily forecast (p10/p50/p90 units) made on forecast_date for target_date.
ProductForecastStat:  per product and training run: its group, the model it uses, and its
                      validation errors, including the daily error spread used by safety stock.
ForecastExplanation:  plain-language drivers (SHAP) of a product's forecast over 7/14/30 days.

All dates are simulated dates. A new timeline deletes every TRAINING run and, through
the cascades, its forecasts, stats and explanations; EVALUATION runs are kept.
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, str_enum
from app.models.enums import ModelRunKind


class ModelRun(Base):
    __tablename__ = "model_runs"
    __table_args__ = (Index("ix_model_runs_kind_trained", "kind", "trained_until"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[ModelRunKind] = mapped_column(str_enum(ModelRunKind, "model_run_kind"), nullable=False)
    model_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # The last simulated day whose data the model saw (training) or the report's data end.
    trained_until: Mapped[date] = mapped_column(Date, nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    artifact_path: Mapped[str | None] = mapped_column(String(255))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job_runs.id", ondelete="SET NULL"))
    timeline_id: Mapped[int | None] = mapped_column(Integer)  # null for EVALUATION runs
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Forecast(Base):
    __tablename__ = "forecasts"
    __table_args__ = (
        CheckConstraint("p10 >= 0 AND p10 <= p50 AND p50 <= p90", name="quantiles_ordered"),
        CheckConstraint("target_date > forecast_date", name="target_after_forecast"),
        Index("ix_forecasts_product_forecast_date", "product_id", "forecast_date"),
        Index("ix_forecasts_target_date", "target_date"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    model_run_id: Mapped[int] = mapped_column(
        ForeignKey("model_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    forecast_date: Mapped[date] = mapped_column(Date, nullable=False)  # simulated day it was made
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    model_name: Mapped[str] = mapped_column(String(32), nullable=False)
    p10: Mapped[float] = mapped_column(Float, nullable=False)  # units
    p50: Mapped[float] = mapped_column(Float, nullable=False)
    p90: Mapped[float] = mapped_column(Float, nullable=False)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ProductForecastStat(Base):
    __tablename__ = "product_forecast_stats"

    model_run_id: Mapped[int] = mapped_column(ForeignKey("model_runs.id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    product_group: Mapped[str] = mapped_column(String(16), nullable=False)
    model_name: Mapped[str] = mapped_column(String(32), nullable=False)
    daily_error_std: Mapped[float] = mapped_column(Float, nullable=False)  # units/day
    wape: Mapped[float | None] = mapped_column(Float)
    mae: Mapped[float | None] = mapped_column(Float)
    bias: Mapped[float | None] = mapped_column(Float)
    n_obs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ForecastExplanation(Base):
    __tablename__ = "forecast_explanations"

    model_run_id: Mapped[int] = mapped_column(ForeignKey("model_runs.id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    forecast_date: Mapped[date] = mapped_column(Date, primary_key=True)
    horizon: Mapped[int] = mapped_column(SmallInteger, primary_key=True)  # 7, 14 or 30
    model_name: Mapped[str] = mapped_column(String(32), nullable=False)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
