"""The shop's planning calendar: which future days are expected to be closed.

Two sets of rules (CalendarRules):
  - DATASET (simulation mode): the UK shop of the dataset, described below.
  - a live business (LIVE mode): closed on its chosen weekdays; the public holidays
    of its country are calendar FEATURES only (many shops trade on holidays).
The rules in force are held in a context variable, set once per request or job by
services.business_service.activate(); the default is DATASET.

Forecasts need to know which target days are closed, so they can predict 0 there.
For PAST days the actual trading calendar (store_days) is used. For FUTURE days
it can't be: store_days is derived from the dataset, and reading it ahead of the
simulated date would reveal unplanned closures in advance. Instead, future days
follow this rule, which reproduces every closed day in the dataset:

    closed = Saturday
          or an England bank holiday
          or Easter Sunday
          or the Christmas closure, 24 December to 3 January

(Only one dataset day disagrees: Saturday 2009-12-05 was open.)
Pure: no database, no clock.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache

import holidays
from dateutil.easter import easter

CHRISTMAS_CLOSURE = ((12, 24), (1, 3))  # (month, day) first and last closed day, inclusive
SATURDAY = 5


@dataclass(frozen=True)
class CalendarRules:
    """dataset=True: the dataset shop's calendar. Otherwise a live business's rules."""

    dataset: bool = True
    closed_weekdays: frozenset[int] = field(default_factory=frozenset)  # 0 = Monday
    holiday_country: str = "IN"


DATASET_RULES = CalendarRules()
_rules: ContextVar[CalendarRules] = ContextVar("calendar_rules", default=DATASET_RULES)


def active_rules() -> CalendarRules:
    return _rules.get()


def set_rules(rules: CalendarRules) -> Token:
    return _rules.set(rules)


def reset_rules(token: Token) -> None:
    _rules.reset(token)


@contextmanager
def use_rules(rules: CalendarRules) -> Iterator[None]:
    token = _rules.set(rules)
    try:
        yield
    finally:
        _rules.reset(token)


def supported_countries() -> set[str]:
    return set(holidays.list_supported_countries())


@lru_cache(maxsize=64)
def _holidays(country: str, subdiv: str | None, year: int) -> frozenset[date]:
    return frozenset(holidays.country_holidays(country, subdiv=subdiv, years=[year]).keys())


def bank_holidays(year: int) -> frozenset[date]:
    """Public holidays of a year under the active rules: England (and Wales) bank
    holidays, including substitute days, for the dataset; else the business's country."""
    rules = active_rules()
    if rules.dataset:
        return _holidays("UK", "ENG", year)
    return _holidays(rules.holiday_country, None, year)


def in_christmas_closure(day: date) -> bool:
    (m1, d1), (m2, d2) = CHRISTMAS_CLOSURE
    return (day.month, day.day) >= (m1, d1) or (day.month, day.day) <= (m2, d2)


def is_bank_holiday(day: date) -> bool:
    return day in bank_holidays(day.year)


def planned_closed(day: date) -> bool:
    """Is the shop expected to be closed on this day?"""
    rules = active_rules()
    if not rules.dataset:
        return day.weekday() in rules.closed_weekdays
    return (
        day.weekday() == SATURDAY
        or is_bank_holiday(day)
        or day == easter(day.year)
        or in_christmas_closure(day)
    )


def near_bank_holiday(day: date) -> bool:
    """The trading day before or after a bank holiday (demand often shifts there)."""
    return is_bank_holiday(day - timedelta(days=1)) or is_bank_holiday(day + timedelta(days=1))


def days_until_christmas(day: date) -> int:
    """Days from `day` to the next 25 December (0 on Christmas Day)."""
    christmas = date(day.year, 12, 25)
    if day > christmas:
        christmas = date(day.year + 1, 12, 25)
    return (christmas - day).days


def is_pre_christmas(day: date) -> bool:
    """The pre-Christmas season: 1 September to 23 December."""
    return (day.month >= 9) and not (day.month == 12 and day.day > 23)
