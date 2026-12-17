"""The simulation clock: the ONLY source of "today" for business logic.

Never call datetime.now() / date.today() for business purposes; call get_today()
or get_now() instead. Phase 1 only reads the clock; moving it forward comes later.
"""

from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.simulation_state import SimulationState

STATE_ID = 1


def get_today(db: Session) -> date:
    state = db.get(SimulationState, STATE_ID)
    return state.sim_date if state else settings.SIM_START_DATE


def is_default(db: Session) -> bool:
    return db.get(SimulationState, STATE_ID) is None


def get_now(db: Session) -> datetime:
    """Simulated date combined with the real UTC time of day.

    The time-of-day part only keeps events within one simulated day in the order
    they happened; the date part always comes from the simulation clock.
    """
    wall = datetime.now(timezone.utc)
    return datetime.combine(get_today(db), wall.timetz())
