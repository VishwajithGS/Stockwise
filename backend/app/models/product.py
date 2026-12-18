from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.category import Category
from app.models.supplier import Supplier


class Product(TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        # Last line of defence: the inventory service already rejects negative stock.
        CheckConstraint("current_stock >= 0", name="current_stock_non_negative"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint("unit_cost >= 0", name="unit_cost_non_negative"),
        CheckConstraint("service_level > 0 AND service_level < 1", name="service_level_range"),
        CheckConstraint("review_period_days >= 1", name="review_period_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True
    )
    # Money in GBP (the dataset's currency)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # Only ever changed by services.inventory_service.apply_stock_change
    current_stock: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    service_level: Mapped[float] = mapped_column(Float, nullable=False, default=0.95, server_default="0.95")
    review_period_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=7, server_default="7"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # True when unit_cost was generated rather than taken from real data.
    is_synthetic_cost: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # One of the top products by units sold before the forecast selection cutoff
    # (see ASSUMPTIONS.md); only these get demand forecasts.
    is_forecast_product: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false(), index=True
    )

    category: Mapped[Category | None] = relationship(lazy="raise")
    supplier: Mapped[Supplier | None] = relationship(lazy="raise")
