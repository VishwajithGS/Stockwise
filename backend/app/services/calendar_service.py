"""The shop's trading calendar (store_days) and trading-day windows.

Simulation: a day is open when the dataset has any transaction on it (UTC dates):
Saturdays, the Christmas closures and some bank holidays are closed.
Live: a day is open when the business recorded a sale on it, or when it is not
one of its regular closed weekdays (a quiet open day is still an open day). It
covers the first recorded sale up to today, and is rebuilt after a history import
and every night.
Averages "per day" in analytics divide by open days, so closed days don't pull
them down. Days missing from store_days (outside the data, or an empty table) count
as open.
"""

from datetime import date, timedelta

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core import business
from app.models.analytics import StoreDay
from app.services import clock_service

REBUILD_SQL = text(
    """
    WITH traded AS (
        SELECT DISTINCT (sold_at AT TIME ZONE 'UTC')::date AS day FROM historical_sales
    )
    INSERT INTO store_days (day, is_open)
    SELECT d::date, t.day IS NOT NULL
    FROM generate_series((SELECT min(day) FROM traded), (SELECT max(day) FROM traded),
                         interval '1 day') AS d
    LEFT JOIN traded t ON t.day = d::date
    """
)


LIVE_REBUILD_SQL = text(
    """
    WITH traded AS (
        SELECT DISTINCT (sold_at AT TIME ZONE :tz)::date AS day FROM sales WHERE sold_at < :t1
    )
    INSERT INTO store_days (day, is_open)
    SELECT d::date, (t.day IS NOT NULL) OR NOT ((extract(isodow FROM d)::int - 1) = ANY(:closed))
    FROM generate_series((SELECT min(day) FROM traded), CAST(:until AS date), interval '1 day') AS d
    LEFT JOIN traded t ON t.day = d::date
    """
)


def rebuild_store_days(db: Session) -> tuple[int, int]:
    """Recompute the calendar (from historical_sales in simulation, from the
    business's sales when live). Returns (days, open days). Flushes."""
    db.execute(delete(StoreDay))
    if clock_service.is_live(db):
        ctx = business.current()
        today = clock_service.get_today(db)
        db.execute(LIVE_REBUILD_SQL, {
            "tz": ctx.tz_name, "t1": clock_service.day_start(today + timedelta(days=1)),
            "until": today, "closed": sorted(ctx.rules.closed_weekdays),
        })
    else:
        db.execute(REBUILD_SQL)
    db.flush()
    days = db.scalar(text("SELECT count(*) FROM store_days")) or 0
    open_days = db.scalar(text("SELECT count(*) FROM store_days WHERE is_open")) or 0
    return int(days), int(open_days)


def history_floor(db: Session) -> date | None:
    """Live mode: the first recorded trading day. Days before it are not "open days
    with no sales": the business has no data for them, so windows stop there.
    (Simulation: None; its timelines always start with 90 days of history.)"""
    if not clock_service.is_live(db):
        return None
    return db.scalar(select(func.min(StoreDay.day)))


def open_days_between(db: Session, start: date, end: date) -> int:
    """Open days in [start, end] (missing calendar days count as open; live mode
    counts nothing before the first recorded trading day)."""
    floor = history_floor(db)
    if floor is not None:
        start = max(start, floor)
    if end < start:
        return 0
    closed = db.scalar(
        select(text("count(*)"))
        .select_from(StoreDay)
        .where(StoreDay.day >= start, StoreDay.day <= end, StoreDay.is_open.is_(False))
    ) or 0
    return (end - start).days + 1 - int(closed)


def last_open_days(db: Session, until: date, n: int) -> list[date]:
    """The `n` most recent open days on or before `until`, newest first.
    Missing calendar days count as open. Live mode stops at the first recorded
    trading day, so a short history gives fewer than `n` days."""
    floor = history_floor(db)
    closed = set(
        db.scalars(
            select(StoreDay.day).where(
                StoreDay.day <= until,
                StoreDay.day > until - timedelta(days=n * 3),
                StoreDay.is_open.is_(False),
            )
        )
    )
    days: list[date] = []
    d = until
    while len(days) < n and (floor is None or d >= floor):
        if d not in closed:
            days.append(d)
        d -= timedelta(days=1)
    return days
