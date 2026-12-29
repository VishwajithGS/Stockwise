"""Sales, financial, inventory health and seasonality analytics.

Every figure is computed on request with SQL aggregates and stops at the end of
simulated today: a requested end date after today is clamped to today, so rows
dated later (which must never exist in sales / lost_sales / daily_stock, but the
filters don't rely on that) are never read.

Sources: sales (what the business actually sold, every source), lost_sales,
products (synthetic unit costs), daily_stock, store_days and app_settings.
historical_sales is never read here.

Per-day averages divide by open days (store_days), so closed days don't drag
them down. Dates are UTC days; weeks start on Monday.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import business
from app.core.errors import BadRequestError
from app.services import calendar_service, clock_service, settings_service
from app.services import inventory_health as health

DEFAULT_PERIOD_DAYS = 90
TOP_LIMIT = 10
PRE_CHRISTMAS_MONTHS = (9, 10, 11)
ZERO = Decimal("0.00")

Granularity = Literal["day", "week", "month"]


# ---------- common ----------


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    today: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


@dataclass(frozen=True)
class Filters:
    category_id: int | None = None
    product_id: int | None = None

    def sql(self, alias: str = "p") -> tuple[str, dict[str, Any]]:
        """AND-clauses on the products alias, with their bound parameters."""
        clauses, params = [], {}
        if self.category_id is not None:
            clauses.append(f"{alias}.category_id = :category_id")
            params["category_id"] = self.category_id
        if self.product_id is not None:
            clauses.append(f"{alias}.id = :product_id")
            params["product_id"] = self.product_id
        return "".join(f" AND {c}" for c in clauses), params


def resolve_period(
    db: Session,
    date_from: date | None,
    date_to: date | None,
    *,
    default_start: date | None = None,
) -> Period:
    """The period actually used: ends at date_to clamped to simulated today, and
    starts at date_from (default: DEFAULT_PERIOD_DAYS days before the end)."""
    today = clock_service.get_today(db)
    end = min(date_to or today, today)
    start = date_from or default_start or end - timedelta(days=DEFAULT_PERIOD_DAYS - 1)
    if start > end:
        raise BadRequestError(
            "The start date must be on or before the end date (and not after simulated today).",
            code="invalid_date_range",
            details={"date_from": start.isoformat(), "date_to": end.isoformat(), "today": today.isoformat()},
        )
    return Period(start, end, today)


def _bounds(start: date, end: date) -> dict[str, Any]:
    """Timestamp bounds [start 00:00, end+1 00:00) in business time (UTC in
    simulation), plus :tz for grouping sales into business days."""
    return {"t0": clock_service.day_start(start), "t1": clock_service.day_start(end + timedelta(days=1)),
            "tz": business.tz_name()}


def _pct_change(current: Decimal | int, previous: Decimal | int) -> float | None:
    if not previous:
        return None
    return float((Decimal(current) - Decimal(previous)) / Decimal(previous))


def _money(value: Any) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"))


# ---------- sales ----------


def _sales_totals(db: Session, start: date, end: date, f: Filters) -> dict:
    where, params = f.sql()
    row = db.execute(
        text(
            f"""
            SELECT count(*) AS lines,
                   coalesce(sum(s.quantity), 0) AS units,
                   coalesce(sum(s.quantity * s.unit_price), 0) AS revenue,
                   coalesce(sum(s.quantity * p.unit_cost), 0) AS cogs,
                   count(DISTINCT s.invoice_no) AS invoices
            FROM sales s JOIN products p ON p.id = s.product_id
            WHERE s.sold_at >= :t0 AND s.sold_at < :t1{where}
            """
        ),
        {**_bounds(start, end), **params},
    ).one()
    return {
        "lines": int(row.lines),
        "units": int(row.units),
        "revenue": _money(row.revenue),
        "cogs": _money(row.cogs),
        "invoices": int(row.invoices),
    }


def sales_analytics(
    db: Session,
    *,
    date_from: date | None,
    date_to: date | None,
    filters: Filters,
    granularity: Granularity = "day",
) -> dict:
    p = resolve_period(db, date_from, date_to)
    where, params = filters.sql()
    open_days = calendar_service.open_days_between(db, p.start, p.end)

    current = _sales_totals(db, p.start, p.end, filters)
    prev_end = p.start - timedelta(days=1)
    prev_start = p.start - timedelta(days=p.days)
    previous = _sales_totals(db, prev_start, prev_end, filters)
    prev_open = calendar_service.open_days_between(db, prev_start, prev_end)

    series = db.execute(
        text(
            f"""
            WITH days AS (
                SELECT d::date AS day, coalesce(sd.is_open, true) AS is_open
                FROM generate_series(CAST(:start AS date), CAST(:end AS date), interval '1 day') AS d
                LEFT JOIN store_days sd ON sd.day = d::date
            ),
            agg AS (
                SELECT (s.sold_at AT TIME ZONE :tz)::date AS day,
                       sum(s.quantity) AS units,
                       sum(s.quantity * s.unit_price) AS revenue,
                       count(DISTINCT s.invoice_no) AS invoices
                FROM sales s JOIN products p ON p.id = s.product_id
                WHERE s.sold_at >= :t0 AND s.sold_at < :t1{where}
                GROUP BY 1
            )
            SELECT date_trunc(:granularity, days.day)::date AS period,
                   coalesce(sum(agg.revenue), 0) AS revenue,
                   coalesce(sum(agg.units), 0) AS units,
                   coalesce(sum(agg.invoices), 0) AS invoices,
                   count(*) FILTER (WHERE days.is_open) AS open_days,
                   count(*) AS days
            FROM days LEFT JOIN agg ON agg.day = days.day
            GROUP BY 1 ORDER BY 1
            """
        ),
        {"start": p.start, "end": p.end, "granularity": granularity, **_bounds(p.start, p.end), **params},
    ).all()

    top_products = db.execute(
        text(
            f"""
            SELECT p.id, p.sku, p.name,
                   sum(s.quantity) AS units, sum(s.quantity * s.unit_price) AS revenue
            FROM sales s JOIN products p ON p.id = s.product_id
            WHERE s.sold_at >= :t0 AND s.sold_at < :t1{where}
            GROUP BY p.id, p.sku, p.name
            ORDER BY revenue DESC, p.id
            LIMIT :limit
            """
        ),
        {**_bounds(p.start, p.end), **params, "limit": TOP_LIMIT},
    ).all()

    top_categories = db.execute(
        text(
            f"""
            SELECT c.id, coalesce(c.name, 'Uncategorised') AS name,
                   sum(s.quantity) AS units, sum(s.quantity * s.unit_price) AS revenue
            FROM sales s JOIN products p ON p.id = s.product_id
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE s.sold_at >= :t0 AND s.sold_at < :t1{where}
            GROUP BY c.id, c.name
            ORDER BY revenue DESC, c.id
            LIMIT :limit
            """
        ),
        {**_bounds(p.start, p.end), **params, "limit": TOP_LIMIT},
    ).all()

    revenue = current["revenue"]

    def share(value: Any) -> float | None:
        return float(Decimal(value) / revenue) if revenue else None

    return {
        "period": {"date_from": p.start, "date_to": p.end, "days": p.days, "open_days": open_days},
        "previous_period": {"date_from": prev_start, "date_to": prev_end, "days": p.days, "open_days": prev_open},
        "today": p.today,
        "granularity": granularity,
        "totals": {
            **{k: current[k] for k in ("lines", "units", "revenue", "invoices")},
            "avg_revenue_per_open_day": _money(revenue / open_days) if open_days else None,
        },
        "previous_totals": {k: previous[k] for k in ("lines", "units", "revenue", "invoices")},
        "growth": {
            "revenue": _pct_change(revenue, previous["revenue"]),
            "units": _pct_change(current["units"], previous["units"]),
            "invoices": _pct_change(current["invoices"], previous["invoices"]),
        },
        "series": [
            {
                "period_start": r.period,
                "revenue": _money(r.revenue),
                "units": int(r.units),
                "invoices": int(r.invoices),
                "open_days": int(r.open_days),
                "days": int(r.days),
            }
            for r in series
        ],
        "top_products": [
            {"id": r.id, "sku": r.sku, "name": r.name, "units": int(r.units),
             "revenue": _money(r.revenue), "share": share(r.revenue)}
            for r in top_products
        ],
        "top_categories": [
            {"id": r.id, "name": r.name, "units": int(r.units),
             "revenue": _money(r.revenue), "share": share(r.revenue)}
            for r in top_categories
        ],
        "currency": business.currency(),
    }


# ---------- inventory health (as of simulated today) ----------


def _health_rows(db: Session, filters: Filters) -> tuple[list[dict], dict]:
    """Metrics and status for every active product (matching the filters)."""
    today = clock_service.get_today(db)
    state = clock_service.get_state(db)
    timeline_start = state.start_date if state else today

    recent_days = calendar_service.last_open_days(db, today, health.RECENT_OPEN_DAYS)
    dead_days = calendar_service.last_open_days(db, today, health.DEAD_OPEN_DAYS)
    recent_start, dead_start = min(recent_days), min(dead_days)
    turnover_start = max(today - timedelta(days=health.TURNOVER_DAYS - 1), timeline_start)
    earliest = min(recent_start, dead_start, turnover_start)
    where, params = filters.sql()

    rows = db.execute(
        text(
            f"""
            WITH s AS (
                SELECT product_id,
                       sum(quantity) FILTER (WHERE sold_at >= :recent_t0) AS sold_recent,
                       sum(quantity) FILTER (WHERE sold_at >= :dead_t0) AS sold_dead,
                       sum(quantity) FILTER (WHERE sold_at >= :turnover_t0) AS sold_turnover
                FROM sales
                WHERE sold_at >= :earliest_t0 AND sold_at < :end_t
                GROUP BY product_id
            ),
            l AS (
                SELECT product_id, sum(quantity) AS lost
                FROM lost_sales
                WHERE occurred_on >= :dead_start AND occurred_on <= :today
                GROUP BY product_id
            ),
            ds AS (
                SELECT product_id,
                       sum(closing_stock) AS stock_sum,
                       count(*) AS stock_days,
                       count(*) FILTER (WHERE closing_stock = 0 AND day = ANY(:recent_days)) AS zero_days
                FROM daily_stock
                WHERE day >= :turnover_start AND day < :today
                GROUP BY product_id
            )
            SELECT p.id, p.sku, p.name, p.current_stock, p.unit_cost, p.is_synthetic_cost,
                   p.review_period_days, p.category_id, c.name AS category_name,
                   p.supplier_id, coalesce(sup.avg_lead_time_days, 0) AS lead_time,
                   coalesce(s.sold_recent, 0) AS sold_recent,
                   coalesce(s.sold_dead, 0) AS sold_dead,
                   coalesce(s.sold_turnover, 0) AS sold_turnover,
                   coalesce(l.lost, 0) AS lost_dead,
                   coalesce(ds.stock_sum, 0) AS stock_sum,
                   coalesce(ds.stock_days, 0) AS stock_days,
                   coalesce(ds.zero_days, 0) AS zero_days
            FROM products p
            LEFT JOIN categories c ON c.id = p.category_id
            LEFT JOIN suppliers sup ON sup.id = p.supplier_id
            LEFT JOIN s ON s.product_id = p.id
            LEFT JOIN l ON l.product_id = p.id
            LEFT JOIN ds ON ds.product_id = p.id
            WHERE p.is_active{where}
            """
        ),
        {
            "recent_t0": clock_service.day_start(recent_start),
            "dead_t0": clock_service.day_start(dead_start),
            "turnover_t0": clock_service.day_start(turnover_start),
            "earliest_t0": clock_service.day_start(earliest),
            "end_t": clock_service.day_start(today + timedelta(days=1)),
            "dead_start": dead_start,
            "today": today,
            "turnover_start": turnover_start,
            "recent_days": recent_days,
            **params,
        },
    ).all()

    today_is_open = today in recent_days
    out = []
    for r in rows:
        stock = int(r.current_stock)
        # Today's closing stock is the live value (it is not in daily_stock yet).
        stock_days = int(r.stock_days) + 1
        avg_stock = (int(r.stock_sum) + stock) / stock_days
        inputs = health.HealthInputs(
            current_stock=stock,
            units_sold_recent=int(r.sold_recent),
            recent_open_days=len(recent_days),
            demand_dead_window=int(r.sold_dead) + int(r.lost_dead),
            lead_time_days=float(r.lead_time),
            review_period_days=int(r.review_period_days),
            units_sold_turnover=int(r.sold_turnover),
            avg_stock_turnover=avg_stock,
            turnover_days=stock_days,
        )
        ads = health.avg_daily_sales(inputs.units_sold_recent, inputs.recent_open_days)
        status = health.classify(inputs)
        out.append(
            {
                "product_id": r.id,
                "sku": r.sku,
                "name": r.name,
                "category_id": r.category_id,
                "category_name": r.category_name,
                "current_stock": stock,
                "unit_cost": _money(r.unit_cost),
                "stock_value": _money(Decimal(r.unit_cost) * stock),
                "is_synthetic_cost": r.is_synthetic_cost,
                "units_sold_recent": inputs.units_sold_recent,
                "avg_daily_sales": round(ads, 3),
                "days_of_cover": _round(health.days_of_cover(stock, ads), 1),
                "sell_through": _round(health.sell_through(inputs.units_sold_recent, stock), 4),
                "turnover": _round(
                    health.turnover_ratio(inputs.units_sold_turnover, avg_stock, stock_days), 2
                ),
                "stockout_days": int(r.zero_days) + (1 if stock == 0 and today_is_open else 0),
                "demand_dead_window": inputs.demand_dead_window,
                "reorder_horizon_days": round(
                    health.reorder_horizon(inputs.lead_time_days, inputs.review_period_days), 1
                ),
                "status": status,
            }
        )
    windows = {
        "as_of": today,
        "timeline_start": timeline_start,
        "recent_start": recent_start,
        "recent_open_days": len(recent_days),
        "dead_start": dead_start,
        "dead_open_days": len(dead_days),
        "turnover_start": turnover_start,
        "turnover_days": (today - turnover_start).days + 1,
    }
    return out, windows


def health_rows(db: Session, product_id: int | None = None) -> list[dict]:
    """Health metrics and status per active product, as of today (used by the
    decision engines, so dead stock and the Health tab apply the same thresholds)."""
    return _health_rows(db, Filters(product_id=product_id))[0]


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


HEALTH_SORTS = {
    "name", "sku", "status", "current_stock", "stock_value", "avg_daily_sales",
    "days_of_cover", "sell_through", "turnover", "stockout_days",
}
_STATUS_ORDER = {s: i for i, s in enumerate(["LOW", "DEAD", "OVERSTOCKED", "HEALTHY"])}


def _sort_rows(rows: list[dict], sort: str) -> list[dict]:
    desc = sort.startswith("-")
    field = sort.lstrip("-")
    if field not in HEALTH_SORTS:
        raise BadRequestError(
            f"Unknown sort '{sort}'. Use one of: {', '.join(sorted(HEALTH_SORTS))} (prefix - for descending).",
            code="invalid_sort",
        )

    def key(r: dict):
        v = r[field]
        if field == "status":
            v = _STATUS_ORDER[r["status"].value]
        elif isinstance(v, str):
            v = v.lower()
        return v

    present = [r for r in rows if r[field] is not None]
    missing = [r for r in rows if r[field] is None]
    present.sort(key=lambda r: (key(r), r["product_id"]), reverse=desc)
    # Products without a value (e.g. no sales, so no days of cover) always go last.
    return present + missing


def _status_summary(rows: list[dict]) -> list[dict]:
    summary = {s: {"status": s, "products": 0, "units": 0, "stock_value": ZERO} for s in health.HealthStatus}
    for r in rows:
        s = summary[r["status"]]
        s["products"] += 1
        s["units"] += r["current_stock"]
        s["stock_value"] += r["stock_value"]
    return list(summary.values())


def inventory_health(
    db: Session,
    *,
    filters: Filters,
    status: health.HealthStatus | None = None,
    search: str | None = None,
    sort: str = "status",
    page: int = 1,
    page_size: int = 25,
) -> dict:
    rows, windows = _health_rows(db, filters)
    summary = _status_summary(rows)
    if status is not None:
        rows = [r for r in rows if r["status"] == status]
    if search and search.strip():
        needle = search.strip().lower()
        rows = [r for r in rows if needle in r["sku"].lower() or needle in r["name"].lower()]
    rows = _sort_rows(rows, sort)
    offset = (page - 1) * page_size
    return {
        "items": rows[offset : offset + page_size],
        "total": len(rows),
        "page": page,
        "page_size": page_size,
        "summary": summary,
        "windows": windows,
        "thresholds": health.thresholds(),
        "currency": business.currency(),
    }


# ---------- financial ----------


def _inventory_value_series(db: Session, lo: date, hi: date, today: date, f: Filters) -> list[Decimal]:
    """Daily inventory value at cost for timeline days in [lo, hi]: closing stock
    from daily_stock for completed days, the live stock for today."""
    if lo > hi:
        return []
    where, params = f.sql()
    values = [
        Decimal(v)
        for (v,) in db.execute(
            text(
                f"""
                SELECT sum(ds.closing_stock * p.unit_cost)
                FROM daily_stock ds JOIN products p ON p.id = ds.product_id
                WHERE ds.day >= :lo AND ds.day <= :hi AND ds.day < :today{where}
                GROUP BY ds.day
                """
            ),
            {"lo": lo, "hi": hi, "today": today, **params},
        ).all()
    ]
    if hi >= today >= lo:
        values.append(_current_inventory_value(db, f))
    return values


def _current_inventory_value(db: Session, f: Filters) -> Decimal:
    where, params = f.sql()
    return Decimal(
        db.scalar(
            text(f"SELECT coalesce(sum(p.current_stock * p.unit_cost), 0) FROM products p WHERE true{where}"),
            params,
        )
    )


def financial_analytics(
    db: Session, *, date_from: date | None, date_to: date | None, filters: Filters
) -> dict:
    p = resolve_period(db, date_from, date_to)
    where, params = filters.sql()
    app_settings = settings_service.get_settings(db)
    rate = Decimal(app_settings.holding_cost_rate)
    state = clock_service.get_state(db)
    timeline_start = state.start_date if state else p.today

    totals = _sales_totals(db, p.start, p.end, filters)
    gross_profit = totals["revenue"] - totals["cogs"]

    lost = db.execute(
        text(
            f"""
            SELECT coalesce(sum(l.quantity), 0) AS units, coalesce(sum(l.lost_revenue), 0) AS revenue
            FROM lost_sales l JOIN products p ON p.id = l.product_id
            WHERE l.occurred_on >= :start AND l.occurred_on <= :end{where}
            """
        ),
        {"start": p.start, "end": p.end, **params},
    ).one()

    # Inventory value at the end of the period (None before the timeline started).
    if p.end == p.today:
        value_end: Decimal | None = _current_inventory_value(db, filters)
    elif p.end >= timeline_start:
        series = _inventory_value_series(db, p.end, p.end, p.today, filters)
        value_end = series[0] if series else ZERO
    else:
        value_end = None

    # Holding cost over the timeline days of the period: sum of daily values x rate / 365.
    lo = max(p.start, timeline_start)
    daily_values = _inventory_value_series(db, lo, p.end, p.today, filters)
    stock_days = len(daily_values)
    avg_value = sum(daily_values, ZERO) / stock_days if stock_days else None
    holding_period = sum(daily_values, ZERO) * rate / 365 if stock_days else None

    rows, windows = _health_rows(db, filters)
    slow = [r for r in rows if r["status"] in (health.HealthStatus.DEAD, health.HealthStatus.OVERSTOCKED)]

    return {
        "period": {"date_from": p.start, "date_to": p.end, "days": p.days},
        "today": p.today,
        "revenue": totals["revenue"],
        "units": totals["units"],
        "cogs": totals["cogs"],
        "gross_profit": _money(gross_profit),
        "gross_margin": float(gross_profit / totals["revenue"]) if totals["revenue"] else None,
        "inventory_value": None if value_end is None else _money(value_end),
        "inventory_value_date": p.end if value_end is not None else None,
        "avg_inventory_value": None if avg_value is None else _money(avg_value),
        "stock_days_covered": stock_days,
        "holding_cost_rate": rate,
        "holding_cost_period": None if holding_period is None else _money(holding_period),
        "holding_cost_annual": None if value_end is None else _money(value_end * rate),
        "slow_moving": {
            "as_of": windows["as_of"],
            "products": len(slow),
            "units": sum(r["current_stock"] for r in slow),
            "value": _money(sum((r["stock_value"] for r in slow), ZERO)),
            "dead_value": _money(sum((r["stock_value"] for r in slow if r["status"] == health.HealthStatus.DEAD), ZERO)),
            "overstocked_value": _money(
                sum((r["stock_value"] for r in slow if r["status"] == health.HealthStatus.OVERSTOCKED), ZERO)
            ),
        },
        "lost_units": int(lost.units),
        "lost_revenue": _money(lost.revenue),
        "costs_are_synthetic": True,
        "holding_cost_is_synthetic": app_settings.holding_cost_is_synthetic,
        "currency": business.currency(),
    }


# ---------- seasonality ----------


def seasonality(
    db: Session, *, date_from: date | None, date_to: date | None, filters: Filters
) -> dict:
    """Weekday x month heatmap and monthly trend per year. Default: all sales
    history up to today."""
    first = db.scalar(text("SELECT min(sold_at) FROM sales"))
    p = resolve_period(db, date_from, date_to, default_start=first.date() if first else None)
    where, params = filters.sql()
    base = f"""
        WITH days AS (
            SELECT d::date AS day, coalesce(sd.is_open, true) AS is_open
            FROM generate_series(CAST(:start AS date), CAST(:end AS date), interval '1 day') AS d
            LEFT JOIN store_days sd ON sd.day = d::date
        ),
        agg AS (
            SELECT (s.sold_at AT TIME ZONE :tz)::date AS day,
                   sum(s.quantity) AS units, sum(s.quantity * s.unit_price) AS revenue
            FROM sales s JOIN products p ON p.id = s.product_id
            WHERE s.sold_at >= :t0 AND s.sold_at < :t1{where}
            GROUP BY 1
        )
    """
    bind = {"start": p.start, "end": p.end, **_bounds(p.start, p.end), **params}

    cells = db.execute(
        text(
            base
            + """
            SELECT extract(isodow FROM days.day)::int AS weekday,
                   extract(month FROM days.day)::int AS month,
                   coalesce(sum(agg.revenue), 0) AS revenue,
                   coalesce(sum(agg.units), 0) AS units,
                   count(*) FILTER (WHERE days.is_open) AS open_days,
                   count(*) AS days
            FROM days LEFT JOIN agg ON agg.day = days.day
            GROUP BY 1, 2 ORDER BY 2, 1
            """
        ),
        bind,
    ).all()

    months = db.execute(
        text(
            base
            + """
            SELECT extract(year FROM days.day)::int AS year,
                   extract(month FROM days.day)::int AS month,
                   coalesce(sum(agg.revenue), 0) AS revenue,
                   coalesce(sum(agg.units), 0) AS units,
                   count(*) FILTER (WHERE days.is_open) AS open_days,
                   count(*) AS days
            FROM days LEFT JOIN agg ON agg.day = days.day
            GROUP BY 1, 2 ORDER BY 1, 2
            """
        ),
        bind,
    ).all()

    def per_open_day(revenue: Any, open_days: int) -> Decimal | None:
        return _money(Decimal(revenue) / open_days) if open_days else None

    heatmap = [
        {
            "weekday": r.weekday,
            "month": r.month,
            "revenue": _money(r.revenue),
            "units": int(r.units),
            "open_days": int(r.open_days),
            "days": int(r.days),
            "revenue_per_open_day": per_open_day(r.revenue, int(r.open_days)),
        }
        for r in cells
    ]
    monthly = [
        {
            "year": r.year,
            "month": r.month,
            "revenue": _money(r.revenue),
            "units": int(r.units),
            "open_days": int(r.open_days),
            "days": int(r.days),
            "revenue_per_open_day": per_open_day(r.revenue, int(r.open_days)),
        }
        for r in months
    ]

    # Pre-Christmas peak: share of each complete year's revenue in Sep-Nov.
    by_year: dict[int, dict[str, Decimal]] = defaultdict(lambda: {"total": ZERO, "peak": ZERO})
    for m in monthly:
        by_year[m["year"]]["total"] += m["revenue"]
        if m["month"] in PRE_CHRISTMAS_MONTHS:
            by_year[m["year"]]["peak"] += m["revenue"]
    years = []
    for year, v in sorted(by_year.items()):
        complete = p.start <= date(year, 1, 1) and p.end >= date(year, 12, 31)
        years.append(
            {
                "year": year,
                "complete": complete,
                "revenue": _money(v["total"]),
                "pre_christmas_revenue": _money(v["peak"]),
                "pre_christmas_share": float(v["peak"] / v["total"]) if v["total"] else None,
            }
        )

    # Month with the highest revenue per open day over the whole period.
    month_totals: dict[int, list] = defaultdict(lambda: [ZERO, 0])
    for m in monthly:
        month_totals[m["month"]][0] += m["revenue"]
        month_totals[m["month"]][1] += m["open_days"]
    rates = {mo: rev / od for mo, (rev, od) in month_totals.items() if od}
    peak_month = max(rates, key=rates.get) if rates else None

    return {
        "period": {"date_from": p.start, "date_to": p.end, "days": p.days},
        "today": p.today,
        "heatmap": heatmap,
        "monthly": monthly,
        "years": years,
        "pre_christmas_months": list(PRE_CHRISTMAS_MONTHS),
        "peak_month": peak_month,
        "currency": business.currency(),
    }
