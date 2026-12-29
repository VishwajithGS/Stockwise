"""Tables behind the decision engines (Phase 5).

Recommendation: one suggestion for a product as of a simulated day: REORDER (order
                quantity with its full breakdown), STOCKOUT_RISK or DEAD_STOCK. Each
                decisions run replaces the OPEN ones; ACCEPTED and DISMISSED ones stay
                as history.
Alert:          a condition that needs attention (stockout risk, reorder now per
                supplier, dead stock, overdue delivery). An alert is created when its
                condition starts, updated while it lasts and resolved (resolved_on) when
                it ends, so the same problem never appears twice.

Dates are simulated dates. A new timeline deletes both tables' rows.
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, str_enum
from app.models.enums import AlertSeverity, AlertType, RecommendationStatus, RecommendationType


class Recommendation(TimestampMixin, Base):
    __tablename__ = "recommendations"
    __table_args__ = (
        Index("ix_recommendations_open", "type", "status", "created_for_date"),
        Index("ix_recommendations_product", "product_id", "created_for_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timeline_id: Mapped[int] = mapped_column(Integer, nullable=False)
    created_for_date: Mapped[date] = mapped_column(Date, nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"))
    type: Mapped[RecommendationType] = mapped_column(
        str_enum(RecommendationType, "recommendation_type"), nullable=False
    )
    status: Mapped[RecommendationStatus] = mapped_column(
        str_enum(RecommendationStatus, "recommendation_status"), nullable=False,
        default=RecommendationStatus.OPEN,
    )
    # Sort keys, so the lists can be ordered in SQL: order quantity, stockout
    # probability or value tied up, and the money involved (GBP, at synthetic cost).
    priority: Mapped[float] = mapped_column(nullable=False, default=0.0)
    value: Mapped[float] = mapped_column(nullable=False, default=0.0)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job_runs.id", ondelete="SET NULL"))
    purchase_order_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_orders.id", ondelete="SET NULL"))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # simulated time


class Alert(TimestampMixin, Base):
    __tablename__ = "alerts"
    __table_args__ = (Index("ix_alerts_active", "resolved_on", "type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timeline_id: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[AlertType] = mapped_column(str_enum(AlertType, "alert_type"), nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(str_enum(AlertSeverity, "alert_severity"), nullable=False)
    # What the alert is about (one of these, depending on the type).
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="CASCADE"))
    purchase_order_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_orders.id", ondelete="CASCADE"))
    # Stable identity of the condition, e.g. "STOCKOUT_RISK:product:12".
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_for_date: Mapped[date] = mapped_column(Date, nullable=False)
    last_seen_on: Mapped[date] = mapped_column(Date, nullable=False)
    resolved_on: Mapped[date | None] = mapped_column(Date)
