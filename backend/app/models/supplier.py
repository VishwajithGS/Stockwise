from sqlalchemy import Boolean, CheckConstraint, Float, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Supplier(TimestampMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        CheckConstraint("avg_lead_time_days >= 0", name="avg_lead_time_non_negative"),
        CheckConstraint("lead_time_std_days >= 0", name="lead_time_std_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    contact_name: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(50))
    avg_lead_time_days: Mapped[float] = mapped_column(Float, nullable=False, default=7.0)
    lead_time_std_days: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # True when the supplier and its lead times were generated, not real data.
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
