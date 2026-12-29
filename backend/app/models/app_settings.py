from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, Numeric, SmallInteger, String, func, true
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AppSettings(Base):
    """Single row (id = 1) of business-wide settings."""

    __tablename__ = "app_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("holding_cost_rate >= 0 AND holding_cost_rate <= 1", name="holding_rate_range"),
        CheckConstraint("ordering_cost >= 0", name="ordering_cost_non_negative"),
        CheckConstraint("closed_weekdays <@ ARRAY[0,1,2,3,4,5,6]::smallint[]", name="closed_weekdays_range"),
        CheckConstraint("char_length(currency) = 3", name="currency_code"),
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
    # Fixed cost of placing one product order (GBP), used by backtesting. An assumption.
    ordering_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("20.00"), server_default="20.00"
    )
    ordering_cost_is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # ---- live mode only (the simulation always uses GBP, UTC and the dataset calendar) ----
    # ISO 4217 code of the business's currency.
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    # IANA time zone: where "today" and day boundaries are taken from.
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata", server_default="Asia/Kolkata")
    # Weekdays the shop is closed (0 = Monday ... 6 = Sunday); forecasts predict 0 there.
    closed_weekdays: Mapped[list[int]] = mapped_column(
        ARRAY(SmallInteger), nullable=False, default=list, server_default="{}"
    )
    # Country whose public holidays are calendar features (holidays library code).
    holiday_country: Mapped[str] = mapped_column(String(8), nullable=False, default="IN", server_default="IN")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
