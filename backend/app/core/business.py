"""The business context: mode, currency, time zone and calendar rules in force.

StockWise runs in one of two modes (simulation_state.mode):
  - SIMULATION: the UCI dataset replayed by the simulation clock. Money in GBP, days
    cut at midnight UTC (the dataset's times), the dataset shop's calendar.
  - LIVE: a real business with its own data. "Today" is the real date in the
    business's time zone; currency, time zone and closed weekdays come from
    app_settings.

The context is loaded from the database once per request (api.deps.load_business,
a router dependency) and once per background job (jobs.runner), and held in a
context variable so deep, database-free code (day boundaries, money labels,
closed days) can read it. clock_service.get_today() refuses to answer in LIVE mode
when the context was not loaded, so a missing context fails loudly, never silently.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import timezone, tzinfo

from app.ml import calendar

SIMULATION = "SIMULATION"
LIVE = "LIVE"
SIMULATION_CURRENCY = "GBP"


@dataclass(frozen=True)
class BusinessContext:
    mode: str = SIMULATION
    currency: str = SIMULATION_CURRENCY
    zone: tzinfo = timezone.utc
    tz_name: str = "UTC"  # the zone's IANA name, for SQL "AT TIME ZONE :tz"
    rules: calendar.CalendarRules = field(default_factory=lambda: calendar.DATASET_RULES)
    # True once loaded from the database (the default context is not).
    loaded: bool = False

    @property
    def is_live(self) -> bool:
        return self.mode == LIVE


SIMULATION_CONTEXT = BusinessContext()
_current: ContextVar[BusinessContext] = ContextVar("business_context", default=SIMULATION_CONTEXT)


def current() -> BusinessContext:
    return _current.get()


def currency() -> str:
    return _current.get().currency


def tz_name() -> str:
    return _current.get().tz_name


def set_context(ctx: BusinessContext) -> None:
    """Set for the rest of the current context (a request task or a job thread)."""
    _current.set(ctx)
    calendar.set_rules(ctx.rules)


@contextmanager
def use(ctx: BusinessContext) -> Iterator[BusinessContext]:
    token = _current.set(ctx)
    rules_token = calendar.set_rules(ctx.rules)
    try:
        yield ctx
    finally:
        calendar.reset_rules(rules_token)
        _current.reset(token)
