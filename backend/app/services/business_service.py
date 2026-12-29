"""Loads the business context (core.business) from the database.

SIMULATION mode always gives the simulation context (GBP, UTC, dataset calendar),
whatever app_settings says, so the dataset's results never change. LIVE mode takes
currency, time zone and calendar rules from app_settings.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core import business
from app.ml.calendar import CalendarRules
from app.models.app_settings import AppSettings
from app.models.enums import ClockMode
from app.models.simulation_state import SimulationState


def load(db: Session) -> business.BusinessContext:
    state = db.get(SimulationState, 1)
    if state is None or state.mode != ClockMode.LIVE:
        return business.BusinessContext(loaded=True)
    s = db.get(AppSettings, 1) or AppSettings()
    timezone_name = s.timezone or "Asia/Kolkata"
    return business.BusinessContext(
        mode=business.LIVE,
        currency=s.currency or "INR",
        zone=ZoneInfo(timezone_name),
        tz_name=timezone_name,
        rules=CalendarRules(
            dataset=False,
            closed_weekdays=frozenset(int(d) for d in (s.closed_weekdays or [])),
            holiday_country=s.holiday_country or "IN",
        ),
        loaded=True,
    )


def refresh(db: Session) -> business.BusinessContext:
    """Reload after the mode or the business settings changed, for the rest of this request or job."""
    ctx = load(db)
    business.set_context(ctx)
    return ctx


@contextmanager
def activate(db: Session) -> Iterator[business.BusinessContext]:
    """Load the context and make it current until the block ends."""
    with business.use(load(db)) as ctx:
        yield ctx
