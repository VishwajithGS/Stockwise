from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SimulationState(Base):
    """Single row (id = 1) holding the simulated "today". Read via services.clock_service only."""

    __tablename__ = "simulation_state"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    sim_date: Mapped[date] = mapped_column(Date, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
