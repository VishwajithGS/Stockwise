"""Inventory health: thresholds, metric formulas and the classification.

Pure functions with no database, so they can be tested on their own. The SQL that
gathers the inputs lives in analytics_service.inventory_health(). Thresholds and
their reasoning are documented in ASSUMPTIONS.md (section 8); change both together.

Windows (all ending at simulated today):
  - "recent": the last RECENT_OPEN_DAYS open days. Average daily sales, sell-through
    and stockout days use it.
  - "dead": the last DEAD_OPEN_DAYS open days. A product with no demand at all in
    it (nothing sold, nothing lost) is DEAD.
  - "turnover": the last TURNOVER_DAYS calendar days, limited to the timeline
    (stock levels before the start date are unknown).

Classification, first match wins:
  1. DEAD         no demand (sold + lost) in the dead window
  2. LOW          stock is 0, or days of cover < supplier lead time + review period
  3. OVERSTOCKED  days of cover > OVERSTOCK_COVER_DAYS (or stock with no recent sales)
  4. HEALTHY      everything else
"""

import enum
from dataclasses import dataclass

RECENT_OPEN_DAYS = 28
DEAD_OPEN_DAYS = 90
TURNOVER_DAYS = 90
# Below this many timeline days the turnover ratio is too noisy to show.
MIN_TURNOVER_DAYS = 14
OVERSTOCK_COVER_DAYS = 90.0


class HealthStatus(str, enum.Enum):
    HEALTHY = "HEALTHY"
    LOW = "LOW"
    OVERSTOCKED = "OVERSTOCKED"
    DEAD = "DEAD"


@dataclass(frozen=True)
class HealthInputs:
    current_stock: int
    units_sold_recent: int  # in the recent window
    recent_open_days: int  # open days in the recent window (normally 28)
    demand_dead_window: int  # units sold + units lost in the dead window
    lead_time_days: float  # supplier average lead time (0 when no supplier)
    review_period_days: int
    units_sold_turnover: int  # in the turnover window (timeline days only)
    avg_stock_turnover: float | None  # average closing stock over those days
    turnover_days: int  # timeline days in the turnover window


def avg_daily_sales(units: int, open_days: int) -> float:
    return units / open_days if open_days > 0 else 0.0


def days_of_cover(stock: int, daily_sales: float) -> float | None:
    """Open days the current stock lasts at the recent sales rate (None: no sales)."""
    if daily_sales <= 0:
        return None
    return stock / daily_sales


def sell_through(units_sold: int, stock: int) -> float | None:
    """Share of the available units that sold: sold / (sold + stock on hand)."""
    total = units_sold + stock
    return units_sold / total if total > 0 else None


def turnover_ratio(units_sold: int, avg_stock: float | None, days: int) -> float | None:
    """Annualised turnover: cost of goods sold / average inventory at cost. The unit
    cost cancels out, so this is units sold / average units on hand, x 365 / days."""
    if avg_stock is None or avg_stock <= 0 or days < MIN_TURNOVER_DAYS:
        return None
    return units_sold / avg_stock * 365 / days


def reorder_horizon(lead_time_days: float, review_period_days: int) -> float:
    """Days a reorder takes to make a difference: lead time + review period."""
    return max(lead_time_days, 0.0) + max(review_period_days, 0)


def classify(i: HealthInputs) -> HealthStatus:
    if i.demand_dead_window <= 0:
        return HealthStatus.DEAD
    if i.current_stock <= 0:
        return HealthStatus.LOW
    cover = days_of_cover(i.current_stock, avg_daily_sales(i.units_sold_recent, i.recent_open_days))
    if cover is None:
        # Stock on hand, demand in the last 90 open days, but none in the last 28.
        return HealthStatus.OVERSTOCKED
    if cover < reorder_horizon(i.lead_time_days, i.review_period_days):
        return HealthStatus.LOW
    if cover > OVERSTOCK_COVER_DAYS:
        return HealthStatus.OVERSTOCKED
    return HealthStatus.HEALTHY


def thresholds() -> dict:
    """The thresholds in force, for the API and UI legend."""
    return {
        "recent_open_days": RECENT_OPEN_DAYS,
        "dead_open_days": DEAD_OPEN_DAYS,
        "turnover_days": TURNOVER_DAYS,
        "min_turnover_days": MIN_TURNOVER_DAYS,
        "overstock_cover_days": OVERSTOCK_COVER_DAYS,
        "rules": {
            "DEAD": f"No demand (units sold + units lost) in the last {DEAD_OPEN_DAYS} open days.",
            "LOW": "Out of stock, or days of cover below the supplier's average lead time "
            "plus the product's review period (stock runs out before a new order can arrive).",
            "OVERSTOCKED": f"More than {OVERSTOCK_COVER_DAYS:g} open days of cover, or stock on "
            f"hand with no sales in the last {RECENT_OPEN_DAYS} open days.",
            "HEALTHY": "Everything else.",
        },
    }
