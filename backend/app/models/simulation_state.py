from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Integer, false, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, str_enum
from app.models.enums import ClockMode


class SimulationState(Base):
    """Single row (id = 1) holding the simulated "today". Read via services.clock_service only.

    sim_date is the current simulated date (named sim_date because CURRENT_DATE is a
    reserved SQL function). When sim_date = D, day D has been fully replayed.

    mode is SIMULATION (the dataset, replayed by the clock) or LIVE (a real business:
    "today" is the real date and sim_date / start_date are no longer used). Switching
    to LIVE is one-way; only a full reset (services.workspace_service) goes back.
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
    mode: Mapped[ClockMode] = mapped_column(
        str_enum(ClockMode, "clock_mode"), nullable=False, default=ClockMode.SIMULATION,
        server_default=ClockMode.SIMULATION.value,
    )
    # LIVE only: False during setup (imports, readiness, evaluation); True after
    # "Go live", which turns on the nightly refresh and recommendations.
    setup_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # The real date live setup started on (LIVE only).
    live_since: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
