from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Integer, false, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SimulationState(Base):
    """Single row (id = 1) holding the simulated "today". Read via services.clock_service only.

    sim_date is the current simulated date (named sim_date because CURRENT_DATE is a
    reserved SQL function). When sim_date = D, day D has been fully replayed.
    """

    __tablename__ = "simulation_state"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("sim_date >= start_date", name="sim_date_after_start"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    sim_date: Mapped[date] = mapped_column(Date, nullable=False)
    # The date the current timeline started from (set by clock_service.set_start_date).
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    # True while the clock is being advanced or reset; stops two runs at once.
    is_running: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Incremented by every new timeline. Results computed for one timeline (basket
    # rules, later forecasts) record it and are ignored once it changes.
    timeline_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
