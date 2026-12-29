"""The clock: the ONLY source of "today" for business logic.

Never call datetime.now() / date.today() for business purposes; call get_today()
or get_now() instead. This module reads the clock and owns the clock lock; moving
the clock is done by services.simulation_service.

SIMULATION mode: today is the simulated date (simulation_state.sim_date).
LIVE mode: today is the real date in the business's time zone. This module is the
one place that reads the wall clock for business time, and only in LIVE mode.
Day boundaries (day_start) follow the business context (core.business): midnight
UTC in simulation, midnight in the business's time zone when live.
"""

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import business
from app.core.config import settings
from app.core.errors import ConflictError
from app.models.enums import ClockMode
from app.models.simulation_state import SimulationState

STATE_ID = 1


def get_state(db: Session) -> SimulationState | None:
    return db.get(SimulationState, STATE_ID)


def wall_now(zone) -> datetime:
    """The real current time in `zone`. The only wall-clock read for business time
    (LIVE mode); tests replace it to freeze time."""
    return datetime.now(zone)


def is_live(db: Session) -> bool:
    state = get_state(db)
    return state is not None and state.mode == ClockMode.LIVE


def _live_context() -> business.BusinessContext:
    ctx = business.current()
    if not ctx.is_live:
        # The database says LIVE but this request or job never loaded the business
        # context: refuse rather than answer with simulation rules.
        raise RuntimeError("Live mode, but the business context was not loaded (business_service.activate).")
    return ctx


def get_today(db: Session) -> date:
    state = get_state(db)
    if state is None:
        return settings.SIM_START_DATE
    if state.mode == ClockMode.LIVE:
        return wall_now(_live_context().zone).date()
    return state.sim_date


def is_default(db: Session) -> bool:
    return get_state(db) is None


def get_now(db: Session) -> datetime:
    """The current business time.

    Simulation: the simulated date combined with the real UTC time of day (the
    time-of-day part only keeps events within one simulated day in the order they
    happened; the date part always comes from the simulation clock).
    Live: the real time in the business's time zone.
    """
    if is_live(db):
        return wall_now(_live_context().zone)
    wall = datetime.now(timezone.utc)
    return datetime.combine(get_today(db), wall.timetz())


def day_start(d: date) -> datetime:
    """Midnight at the start of a business day: UTC in simulation (dataset times are
    stored as UTC), the business's time zone when live."""
    return datetime.combine(d, time.min, tzinfo=business.current().zone)


def local_date(moment: datetime) -> date:
    """The business day a stored timestamp falls on."""
    return moment.astimezone(business.current().zone).date()


def visible_until(db: Session) -> datetime:
    """Exclusive upper bound for anything the app may show: the end of simulated today."""
    return day_start(get_today(db) + timedelta(days=1))


# ---------- the clock lock ----------
# simulation_state.is_running stops two clock runs (advance / reset) at once. It is
# claimed with one atomic UPDATE, so two requests can never both get it.


def ensure_state(db: Session) -> SimulationState:
    """The clock row, created at the default start date if it does not exist yet."""
    db.execute(
        insert(SimulationState)
        .values(id=STATE_ID, sim_date=settings.SIM_START_DATE, start_date=settings.SIM_START_DATE)
        .on_conflict_do_nothing(index_elements=["id"])
    )
    return db.get(SimulationState, STATE_ID, populate_existing=True)


def try_claim_lock(db: Session) -> bool:
    """Set is_running if it is not set. Returns False when someone else holds it.
    Does not commit: the caller commits together with its own changes."""
    claimed = db.execute(
        update(SimulationState)
        .where(SimulationState.id == STATE_ID, SimulationState.is_running.is_(False))
        .values(is_running=True)
        .returning(SimulationState.id)
    ).first()
    return claimed is not None


def release_lock(db: Session) -> None:
    """Clear is_running. Does not commit."""
    db.execute(update(SimulationState).where(SimulationState.id == STATE_ID).values(is_running=False))


def require_simulation(db: Session, action: str = "This action") -> None:
    """Refuse simulation-only actions (advance, replay, new start date) in LIVE mode."""
    if is_live(db):
        raise ConflictError(
            f"{action} is only available in simulation mode. StockWise is running on live business data.",
            code="live_mode",
        )


def require_clock_idle(db: Session) -> None:
    """Refuse writes that depend on "today" while the clock is being moved."""
    state = get_state(db)
    if state is not None and state.is_running:
        raise ConflictError(
            "The simulation clock is running. Try again when it finishes.", code="clock_busy"
        )
