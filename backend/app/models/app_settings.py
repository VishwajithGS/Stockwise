from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, Numeric, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AppSettings(Base):
    """Single row (id = 1) of business-wide settings."""

    __tablename__ = "app_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("holding_cost_rate >= 0 AND holding_cost_rate <= 1", name="holding_rate_range"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    # Yearly cost of holding stock, as a fraction of unit cost (0.20 = 20% per year).
    holding_cost_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=Decimal("0.2000"), server_default="0.2000"
    )
    # The holding cost rate is an assumption, not taken from the dataset.
    holding_cost_is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
