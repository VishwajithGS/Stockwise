from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.product import Product


class LostSale(Base):
    """Demand the replay engine could not fill because stock ran out.

    An ESTIMATE of stockout impact: it assumes the customer would have bought the
    full historical quantity at the historical price.
    """

    __tablename__ = "lost_sales"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        Index("ix_lost_sales_product_occurred", "product_id", "occurred_on"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    # Simulated business date and time of the unmet demand
    occurred_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    demand_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # GBP
    invoice_no: Mapped[str | None] = mapped_column(String(32))
    lost_revenue: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # GBP
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    product: Mapped[Product] = relationship(lazy="raise")
