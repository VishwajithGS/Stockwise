"""The shop's trading calendar (store_days) and trading-day windows.

A day is open when the dataset has any transaction on it (UTC dates): Saturdays,
the Christmas closures and some bank holidays are closed. Averages "per day" in
analytics divide by open days, so closed days don't pull them down. Days missing
from store_days (outside the dataset, or an empty table) count as open.
"""

from datetime import date, timedelta

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.models.analytics import StoreDay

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


def rebuild_store_days(db: Session) -> tuple[int, int]:
    """Recompute the calendar from historical_sales. Returns (days, open days). Flushes."""
    db.execute(delete(StoreDay))
    db.execute(REBUILD_SQL)
    db.flush()
    days = db.scalar(text("SELECT count(*) FROM store_days")) or 0
    open_days = db.scalar(text("SELECT count(*) FROM store_days WHERE is_open")) or 0
    return int(days), int(open_days)


def open_days_between(db: Session, start: date, end: date) -> int:
    """Open days in [start, end] (missing calendar days count as open)."""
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
    Missing calendar days count as open."""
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
    while len(days) < n:
        if d not in closed:
            days.append(d)
        d -= timedelta(days=1)
    return days
