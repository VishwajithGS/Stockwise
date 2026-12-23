"""The simulation clock: the ONLY source of "today" for business logic.

Never call datetime.now() / date.today() for business purposes; call get_today()
or get_now() instead. This module reads the clock and owns the clock lock; moving
the clock is done by services.simulation_service.
"""

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ConflictError
from app.models.simulation_state import SimulationState

STATE_ID = 1


def get_state(db: Session) -> SimulationState | None:
    return db.get(SimulationState, STATE_ID)


def get_today(db: Session) -> date:
    state = get_state(db)
    return state.sim_date if state else settings.SIM_START_DATE


def is_default(db: Session) -> bool:
    return get_state(db) is None


def get_now(db: Session) -> datetime:
    """Simulated date combined with the real UTC time of day.

    The time-of-day part only keeps events within one simulated day in the order
    they happened; the date part always comes from the simulation clock.
    """
    wall = datetime.now(timezone.utc)
    return datetime.combine(get_today(db), wall.timetz())


def day_start(d: date) -> datetime:
    """Midnight UTC at the start of a simulated day. Dataset times are stored as UTC."""
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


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


def require_clock_idle(db: Session) -> None:
    """Refuse writes that depend on "today" while the clock is being moved."""
    state = get_state(db)
    if state is not None and state.is_running:
        raise ConflictError(
            "The simulation clock is running. Try again when it finishes.", code="clock_busy"
        )
