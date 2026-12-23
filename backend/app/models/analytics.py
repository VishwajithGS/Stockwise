"""Tables behind analytics (Phase 3).

StoreDay:       the shop's trading calendar, derived from the dataset.
DailyStock:     each product's closing stock for every completed day of the timeline.
AssociationRule: market basket rules from one analytics.market_basket job run.
"""

from datetime import date

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class StoreDay(Base):
    """One row per calendar day of the dataset. is_open is false on days with no
    transactions at all in the dataset (Saturdays, the Christmas closures).

    Used to average per trading day. It is a calendar fact about past days; every
    query that uses it stops at simulated today. Days missing from the table are
    treated as open.
    """

    __tablename__ = "store_days"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False)


class DailyStock(Base):
    """Closing stock of every product on a completed day of the current timeline.

    The replay writes day D-1 when it starts day D, so manual sales, imports and
    adjustments made while the clock showed D-1 are included. "Today" is not
    stored: its value is products.current_stock. Deleted when a new timeline starts.
    """

    __tablename__ = "daily_stock"
    __table_args__ = (CheckConstraint("closing_stock >= 0", name="closing_stock_non_negative"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    closing_stock: Mapped[int] = mapped_column(Integer, nullable=False)


class AssociationRule(Base):
    """One association rule "customers who buy the antecedent also buy the
    consequent", mined from invoices up to `computed_for` (a simulated date)."""

    __tablename__ = "association_rules"
    __table_args__ = (Index("ix_association_rules_job_lift", "job_id", "lift"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job_runs.id", ondelete="CASCADE"), nullable=False)
    computed_for: Mapped[date] = mapped_column(Date, nullable=False)
    antecedent_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    consequent_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    size: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # items in the whole rule
    support: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    lift: Mapped[float] = mapped_column(Float, nullable=False)
    leverage: Mapped[float] = mapped_column(Float, nullable=False)
    conviction: Mapped[float | None] = mapped_column(Float)  # null when infinite
    antecedent_support: Mapped[float] = mapped_column(Float, nullable=False)
    consequent_support: Mapped[float] = mapped_column(Float, nullable=False)
