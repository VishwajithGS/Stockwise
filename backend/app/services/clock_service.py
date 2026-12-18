"""The simulation clock: the ONLY source of "today" for business logic.

Never call datetime.now() / date.today() for business purposes; call get_today()
or get_now() instead. This module only reads the clock; moving it is done by
services.simulation_service.
"""

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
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
