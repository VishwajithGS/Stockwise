"""Data readiness (live mode): how much sales history each product has, and what
that means for its forecasts.

    none      no recorded sales yet
    short     under 90 days of history (first sale to today): the 28-day moving
              average is used, not a forecast model
    basic     90 days to a year: forecast by the model if it is one of the top
              sellers, but yearly patterns (festive seasons) can't be learned yet
    seasonal  a year or more

"Will be forecast" uses the same rule as the live forecast-product selection
(forecast_service.select_live_forecast_products): active, at least 90 days of
history, and among the top 100 by units over the last year. "Evaluate on my data"
needs 90 days for the starting stock plus the backtest's minimum tuning and test
periods. Only data up to today is read.
"""

from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import business
from app.core.config import settings
from app.schemas.common import PageParams
from app.services import backtest_service, clock_service, forecast_service

SEASONAL_DAYS = 365
FORECAST_MIN_DAYS = forecast_service.LIVE_MIN_HISTORY_DAYS
EVALUATION_MIN_DAYS = (settings.STARTING_STOCK_WINDOW_DAYS + backtest_service.MIN_TUNING_DAYS
                       + backtest_service.MIN_TEST_DAYS)
READINESS = ("none", "short", "basic", "seasonal")

PRODUCTS_SQL = text(
    """
    SELECT p.id, p.sku, p.name, p.is_forecast_product,
           (min(s.sold_at) AT TIME ZONE :tz)::date AS first_sale,
           (max(s.sold_at) AT TIME ZONE :tz)::date AS last_sale,
           count(DISTINCT (s.sold_at AT TIME ZONE :tz)::date) AS sale_days,
           coalesce(sum(s.quantity), 0) AS units,
           coalesce(sum(s.quantity) FILTER (WHERE s.sold_at >= :y0), 0) AS units_year
    FROM products p
    LEFT JOIN sales s ON s.product_id = p.id AND s.sold_at < :t1
    WHERE p.is_active
    GROUP BY p.id
    """
)


def classify(history_days: int, has_sales: bool) -> str:
    if not has_sales:
        return "none"
    if history_days < FORECAST_MIN_DAYS:
        return "short"
    if history_days < SEASONAL_DAYS:
        return "basic"
    return "seasonal"


def _method(item: dict) -> str:
    if item["will_forecast"]:
        return "Forecast model (the best of ML and baselines for its group)"
    if item["readiness"] == "none":
        return "Moving average (no sales yet)"
    if item["readiness"] == "short":
        return f"Moving average (under {FORECAST_MIN_DAYS} days of history)"
    return f"Moving average (not among the top {forecast_service.LIVE_FORECAST_PRODUCTS} sellers)"


def _items(db: Session) -> list[dict]:
    today = clock_service.get_today(db)
    rows = db.execute(PRODUCTS_SQL, {
        "tz": business.tz_name(), "t1": clock_service.visible_until(db),
        "y0": clock_service.day_start(today - timedelta(days=forecast_service.LIVE_LOOKBACK_DAYS - 1)),
    }).all()
    items = []
    for r in rows:
        days = (today - r.first_sale).days + 1 if r.first_sale else 0
        items.append({
            "id": r.id, "sku": r.sku, "name": r.name, "first_sale": r.first_sale, "last_sale": r.last_sale,
            "history_days": days, "sale_days": int(r.sale_days), "units": int(r.units),
            "units_year": int(r.units_year), "readiness": classify(days, r.first_sale is not None),
            "is_forecast_product": bool(r.is_forecast_product),
        })
    eligible = sorted((i for i in items if i["history_days"] >= FORECAST_MIN_DAYS and i["units_year"] > 0),
                      key=lambda i: (-i["units_year"], i["id"]))
    chosen = {i["id"] for i in eligible[:forecast_service.LIVE_FORECAST_PRODUCTS]}
    for i in items:
        i["will_forecast"] = i["id"] in chosen
        i["forecast_method"] = _method(i)
    return items


def _summary(db: Session, items: list[dict]) -> dict:
    today = clock_service.get_today(db)
    span = db.execute(text(
        "SELECT (min(sold_at) AT TIME ZONE :tz)::date, (max(sold_at) AT TIME ZONE :tz)::date, count(*), "
        "count(*) FILTER (WHERE invoice_no IS NULL) FROM sales WHERE sold_at < :t1"
    ), {"tz": business.tz_name(), "t1": clock_service.visible_until(db)}).one()
    first, last, lines, no_invoice = span
    history = (today - first).days + 1 if first else 0
    by = {k: sum(1 for i in items if i["readiness"] == k) for k in READINESS}
    messages = []
    if not items:
        messages.append("No products yet: import or add products first.")
    if lines == 0 and items:
        messages.append("No sales history: every product uses a moving average until sales are recorded.")
    if by["none"] and lines:
        messages.append(f"{by['none']:,} product(s) have no sales yet.")
    if by["short"]:
        messages.append(f"{by['short']:,} product(s) have less than {FORECAST_MIN_DAYS} days of history: they use the "
                        "28-day moving average until they have more.")
    if items and lines and not by["seasonal"]:
        messages.append("No product has a full year of history yet, so forecasts can't learn yearly patterns "
                        "(festive seasons, for example).")
    forecast = sum(1 for i in items if i["will_forecast"])
    if forecast:
        messages.append(f"{forecast:,} product(s) will get forecasts from the model; the rest use the moving average.")
    if history < EVALUATION_MIN_DAYS:
        messages.append(f"'Evaluate on my data' needs {EVALUATION_MIN_DAYS} days of history; there are {history}.")
    if no_invoice:
        messages.append(f"{no_invoice:,} sale line(s) have no invoice number: market basket analysis ignores them.")
    return {
        "today": today, "products": len(items), "by_readiness": by, "history_first_day": first,
        "history_last_day": last, "history_days": history, "sales_lines": int(lines),
        "lines_without_invoice": int(no_invoice), "evaluation_possible": history >= EVALUATION_MIN_DAYS and forecast > 0,
        "evaluation_min_days": EVALUATION_MIN_DAYS,
        "thresholds": {"forecast_min_days": FORECAST_MIN_DAYS, "seasonal_days": SEASONAL_DAYS,
                       "top_sellers": forecast_service.LIVE_FORECAST_PRODUCTS,
                       "evaluation_min_days": EVALUATION_MIN_DAYS},
        "messages": messages,
    }


def summary(db: Session) -> dict:
    return _summary(db, _items(db))


def readiness(db: Session, *, readiness_filter: str | None, search: str | None, params: PageParams) -> dict:
    items = _items(db)
    summary_ = _summary(db, items)
    shown = items
    if readiness_filter:
        shown = [i for i in shown if i["readiness"] == readiness_filter]
    if search and search.strip():
        q = search.strip().casefold()
        shown = [i for i in shown if q in i["sku"].casefold() or q in i["name"].casefold()]
    shown.sort(key=lambda i: (-i["units"], i["name"].casefold()))
    page = shown[params.offset:params.offset + params.page_size]
    return {"summary": summary_, "products": {"items": [{**i, "is_forecast_product": i["will_forecast"]} for i in page],
                                              "total": len(shown), "page": params.page,
                                              "page_size": params.page_size}}


def history_days(db: Session) -> int:
    first = db.scalar(text("SELECT (min(sold_at) AT TIME ZONE :tz)::date FROM sales WHERE sold_at < :t1"),
                      {"tz": business.tz_name(), "t1": clock_service.visible_until(db)})
    return (clock_service.get_today(db) - first).days + 1 if isinstance(first, date) else 0
