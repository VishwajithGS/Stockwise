from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, str_enum
from app.models.enums import PurchaseOrderStatus
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User

PO_STATUS = str_enum(PurchaseOrderStatus, "purchase_order_status")


class PurchaseOrder(TimestampMixin, Base):
    """An order to one supplier. *_at fields and expected_arrival are simulated
    business time (from the clock); created_at/updated_at are wall-clock audit times."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint("lead_time_days IS NULL OR lead_time_days >= 1", name="lead_time_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[PurchaseOrderStatus] = mapped_column(
        PO_STATUS, nullable=False, default=PurchaseOrderStatus.DRAFT, index=True
    )
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Actual lead time drawn when the order was placed (synthetic, see ASSUMPTIONS.md)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    # The date the supplier promised (today + its average lead time, rounded up).
    expected_arrival: Mapped[date | None] = mapped_column(Date, index=True)
    # When the goods really arrive: today + a lead time drawn with the supplier's
    # variability. Simulation-only and hidden from the API until delivery; the replay
    # delivers on this date, so an order can be late (OVERDUE_DELIVERY alerts).
    actual_arrival: Mapped[date | None] = mapped_column(Date)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    supplier: Mapped[Supplier] = relationship(lazy="raise")
    creator: Mapped[User | None] = relationship(foreign_keys=[created_by], lazy="raise")
    approver: Mapped[User | None] = relationship(foreign_keys=[approved_by], lazy="raise")
    items: Mapped[list["PurchaseOrderItem"]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        order_by="PurchaseOrderItem.id",
        lazy="raise",
    )
    events: Mapped[list["PurchaseOrderEvent"]] = relationship(
        cascade="all, delete-orphan",
        order_by="PurchaseOrderEvent.id",
        lazy="raise",
    )

    @property
    def number(self) -> str:
        return f"PO-{self.id:06d}"


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"
    __table_args__ = (
        UniqueConstraint("purchase_order_id", "product_id", name="uq_purchase_order_items_po_product"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_cost >= 0", name="unit_cost_non_negative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # GBP

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="items", lazy="raise")
    product: Mapped[Product] = relationship(lazy="raise")


class PurchaseOrderEvent(Base):
    """Status timeline: one row per status change (and the creation)."""

    __tablename__ = "purchase_order_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status: Mapped[PurchaseOrderStatus | None] = mapped_column(
        str_enum(PurchaseOrderStatus, "purchase_order_event_from")
    )
    to_status: Mapped[PurchaseOrderStatus] = mapped_column(
        str_enum(PurchaseOrderStatus, "purchase_order_event_to"), nullable=False
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Simulated business time
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped[User | None] = relationship(lazy="raise")
