from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, str_enum
from app.models.enums import SaleSource
from app.models.product import Product
from app.models.user import User


class HistoricalSale(Base):
    """Cleaned Online Retail II lines: the demand the replay engine plays back.

    Read-only input for app/simulation and for starting-stock calculations, always
    with an explicit cutoff date. Never returned directly by the API: rows here
    may lie in the simulated future.
    """

    __tablename__ = "historical_sales"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        Index("ix_historical_sales_product_sold", "product_id", "sold_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_no: Mapped[str] = mapped_column(String(32), nullable=False)
    sold_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # GBP
    customer_ref: Mapped[str | None] = mapped_column(String(32))
    country: Mapped[str | None] = mapped_column(String(64))
    # True when the quantity was capped by the outlier rule; original_quantity keeps the raw value.
    was_capped: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    original_quantity: Mapped[int | None] = mapped_column(Integer)


class Sale(Base):
    """A sale that has happened in the app's timeline (never after the simulated today).

    IMPORTED: dataset history before the start date (or a CSV import).
    SIMULATED: what the replay engine actually sold (limited by stock).
    MANUAL: recorded by a user.
    """

    __tablename__ = "sales"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        Index("ix_sales_product_sold", "product_id", "sold_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # GBP
    invoice_no: Mapped[str | None] = mapped_column(String(32), index=True)
    # Business time (simulated), never wall-clock time.
    sold_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    source: Mapped[SaleSource] = mapped_column(str_enum(SaleSource, "sale_source"), nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    product: Mapped[Product] = relationship(lazy="raise")
    user: Mapped[User | None] = relationship(lazy="raise")
