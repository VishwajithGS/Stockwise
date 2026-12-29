"""Decision formulas (Phase 5): reorder, safety stock, stockout risk, dead stock and
the newsvendor quantity. Pure functions: no database, no clock, no randomness
except through an explicit seed. Every function returns its intermediate values so
the explanation shown to the user can be built from them, and so Phase 6
backtesting can reuse exactly the same rules.

Thresholds and their reasoning are in ASSUMPTIONS.md (section 11); change both together.

Reorder (order-up-to policy, reviewed every R days):
    P              = L + R                     protection period (days)
    safety stock   = z(service level) x sigma x sqrt(P)
    target         = forecast demand over the next P days + safety stock
    order quantity = ceil(max(0, target - stock - on order - in draft))

  L is the supplier's average lead time rounded up to whole days, R the product's
  review period. sigma is the daily forecast error spread (Phase 4) or, for products
  without a forecast, the spread of daily demand. The formula treats each day's
  error as independent, the textbook assumption (see ASSUMPTIONS.md).

Stockout risk: the share of simulated demand paths over the next L days (the
earliest a new order could arrive) in which demand exceeds the stock available,
counting purchase orders on their promised arrival day.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from functools import lru_cache

import numpy as np
from scipy.stats import norm

# p10 and p90 are 1.2816 standard deviations from the median of a normal distribution.
Z_P90 = float(norm.ppf(0.9))

N_SAMPLES = 2000
SEED = 42
DEFAULT_ERROR_CORRELATION = 0.3

RISK_HIGH = 0.50  # stockout probability at or above this: HIGH
RISK_MEDIUM = 0.20  # at or above this: MEDIUM; below: LOW

FAST_SELLER_SHARE = 0.20  # bundle partners: the top 20% of products by units sold
FORECAST_DAYS_FOR_DEAD_STOCK = 30

DEMAND_FORECAST = "forecast"
DEMAND_MOVING_AVERAGE = "moving_average"


# ---------- reorder ----------


def lead_time_days(avg_lead_time: float) -> int:
    """Supplier lead time used in decisions: the average rounded up (at least 1 day)."""
    return max(1, math.ceil(avg_lead_time))


def protection_period(lead_time: int, review_period: int) -> int:
    """Days an order has to cover: until it arrives plus until the next review."""
    return int(lead_time) + int(review_period)


def z_value(service_level: float) -> float:
    if not 0 < service_level < 1:
        raise ValueError("service_level must be between 0 and 1 (exclusive).")
    return _z(float(service_level))


@lru_cache(maxsize=256)
def _z(service_level: float) -> float:
    # norm.ppf costs ~0.2 ms a call and products share a few service levels.
    return float(norm.ppf(service_level))


def safety_stock(service_level: float, sigma: float, period_days: float) -> float:
    """z x sigma x sqrt(P). Never negative: a service level below 50% gives z < 0,
    which would mean planning to run out, so it is floored at 0."""
    return max(0.0, z_value(service_level) * max(sigma, 0.0) * math.sqrt(max(period_days, 0.0)))


@dataclass(frozen=True)
class ReorderInputs:
    forecast_over_period: float  # units expected over the next P days
    sigma: float  # daily forecast error spread (units)
    lead_time_days: int
    review_period_days: int
    service_level: float
    current_stock: int
    on_order: int = 0  # APPROVED + ORDERED purchase orders
    in_draft: int = 0  # DRAFT purchase orders (not on order yet, but already planned)
    demand_source: str = DEMAND_FORECAST


def reorder(i: ReorderInputs) -> dict:
    """The order-up-to calculation with every intermediate value."""
    period = protection_period(i.lead_time_days, i.review_period_days)
    z = z_value(i.service_level)
    ss = safety_stock(i.service_level, i.sigma, period)
    target = i.forecast_over_period + ss
    position = i.current_stock + i.on_order + i.in_draft
    raw = target - position
    return {
        "inputs": asdict(i),
        "protection_period_days": period,
        "z": round(z, 4),
        "safety_stock": ss,
        "target": target,
        "inventory_position": position,
        "raw_order": raw,
        "order_quantity": int(math.ceil(raw)) if raw > 0 else 0,
    }


def reorder_point(demand_over_lead_time: float, sigma: float, lead_time: int, service_level: float) -> float:
    """Stock below which waiting for the next review risks running out before an order
    placed now could arrive: lead-time demand + safety stock over the lead time."""
    return demand_over_lead_time + safety_stock(service_level, sigma, lead_time)


MA_OPEN_DAYS = 28  # the moving-average fallback looks at the last 28 open days


def moving_average(open_day_units: Sequence[float]) -> tuple[float, float]:
    """Mean and spread (sample standard deviation) of daily demand over recent open
    days: the demand estimate for products without a forecast (Phase 5) and the
    MA_ORDER_UP_TO backtest strategy (Phase 6). Planned closed days ahead get 0."""
    v = np.asarray(open_day_units, dtype=float)
    if v.size == 0:
        return 0.0, 0.0
    return float(v.mean()), float(v.std(ddof=1)) if v.size > 1 else 0.0


def _n(x: float, digits: int = 0) -> str:
    return f"{x:,.{digits}f}"


def explain_reorder(b: dict, drivers: Sequence[str] = ()) -> str:
    """Plain-language explanation built from a reorder() breakdown."""
    i = b["inputs"]
    period, ss, target = b["protection_period_days"], b["safety_stock"], b["target"]
    source = (
        "the forecast"
        if i["demand_source"] == DEMAND_FORECAST
        else "the 28-day moving average of demand (this product has no forecast model)"
    )
    pct = f"{i['service_level'] * 100:g}%"
    parts = [
        f"forecast demand over the next {period} days ({i['lead_time_days']}-day lead time + "
        f"{i['review_period_days']}-day review) is {_n(i['forecast_over_period'])}, from {source}",
        f"safety stock for {pct} service is {_n(ss)} ({b['z']:.2f} × {i['sigma']:.1f} × √{period})",
        f"so the target is {_n(target)}",
    ]
    have = [f"{i['current_stock']:,} in stock"]
    if i["on_order"]:
        have.append(f"{i['on_order']:,} on order")
    if i["in_draft"]:
        have.append(f"{i['in_draft']:,} in draft orders")
    if b["order_quantity"] > 0:
        head = f"Order {b['order_quantity']:,} units"
        tail = (
            f"You have {' and '.join(have)}, so {_n(target)} − {b['inventory_position']:,} = "
            f"{_n(b['raw_order'], 1)}, rounded up to {b['order_quantity']:,}."
        )
    else:
        head = "No order needed"
        tail = f"You have {' and '.join(have)}, which already covers the target."
    text = f"{head}: {parts[0]}; {parts[1]}; {parts[2]}. {tail}"
    if drivers:
        text += " Main forecast drivers: " + "; ".join(d.rstrip(".") for d in drivers) + "."
    return text


# ---------- demand sampling ----------


def sample_demand(
    p50: Sequence[float],
    p10: Sequence[float] | None = None,
    p90: Sequence[float] | None = None,
    sigma: Sequence[float] | float | None = None,
    rho: float = DEFAULT_ERROR_CORRELATION,
    n: int = N_SAMPLES,
    seed: int = SEED,
) -> np.ndarray:
    """Simulated daily demand paths, shape (n, days).

    Each day follows its own forecast: below the median the spread is set by p10,
    above it by p90 (a split normal, so the p10/p50/p90 are reproduced), or by a
    symmetric sigma when there are no quantiles. Days are linked by one shared
    factor with correlation rho, because forecast errors come in streaks (Phase 4
    measures rho per group). Negative draws are cut to 0. Days with p50 = 0 and no
    spread (closed days) are always 0.
    """
    med = np.asarray(p50, dtype=float)
    days = med.shape[0]
    if p10 is not None and p90 is not None:
        lo = np.maximum(med - np.asarray(p10, dtype=float), 0.0) / Z_P90
        hi = np.maximum(np.asarray(p90, dtype=float) - med, 0.0) / Z_P90
    else:
        s = np.broadcast_to(np.asarray(0.0 if sigma is None else sigma, dtype=float), (days,))
        lo = hi = np.maximum(s, 0.0)
    rho = float(np.clip(rho, 0.0, 0.99))
    rng = np.random.default_rng(seed)
    common = rng.standard_normal((n, 1))
    own = rng.standard_normal((n, days))
    z = math.sqrt(rho) * common + math.sqrt(1.0 - rho) * own
    paths = med + np.where(z < 0, z * lo, z * hi)
    return np.clip(paths, 0.0, None)


def run_stock(demand: np.ndarray, stock: float, arrivals: Sequence[float] | None = None) -> dict:
    """Play demand paths against stock, one day at a time: arrivals first, then demand
    up to the stock on hand; the rest is lost (the replay engine's rules).

    Returns per-path arrays: units sold, units lost, closing stock per day, and
    whether the path ran out.
    """
    n, days = demand.shape
    arr = np.zeros(days) if arrivals is None else np.asarray(arrivals, dtype=float)
    on_hand = np.full(n, float(stock))
    sold = np.zeros(n)
    lost = np.zeros(n)
    closing = np.zeros((n, days))
    for t in range(days):
        on_hand += arr[t]
        filled = np.minimum(demand[:, t], on_hand)
        sold += filled
        lost += demand[:, t] - filled
        on_hand -= filled
        closing[:, t] = on_hand
    return {"sold": sold, "lost": lost, "closing": closing, "ran_out": lost > 1e-9}


def stockout_probability(demand: np.ndarray, stock: float, arrivals: Sequence[float] | None = None) -> dict:
    """Probability that demand exceeds the available stock on any day of the paths."""
    if demand.size == 0:
        return {"probability": 0.0, "expected_lost_units": 0.0}
    r = run_stock(demand, stock, arrivals)
    return {"probability": float(r["ran_out"].mean()), "expected_lost_units": float(r["lost"].mean())}


def risk_level(probability: float) -> str:
    if probability >= RISK_HIGH:
        return "HIGH"
    if probability >= RISK_MEDIUM:
        return "MEDIUM"
    return "LOW"


def days_of_cover(stock: float, avg_daily_demand: float) -> float | None:
    """Calendar days the stock lasts at the average forecast daily demand."""
    if avg_daily_demand <= 0:
        return None
    return stock / avg_daily_demand


def explain_stockout(p: float, level: str, stock: int, lead_time: int, cover: float | None,
                     arriving: int = 0) -> str:
    cover_text = "no demand is expected" if cover is None else f"stock covers about {cover:.1f} days of forecast demand"
    arriving_text = f", with {arriving:,} more arriving on order" if arriving else ""
    if stock <= 0 and not arriving:
        return (
            f"{level.capitalize()} stockout risk: out of stock, and demand is expected in {p * 100:.0f}% of "
            f"{N_SAMPLES:,} simulated paths over the next {lead_time} days, before a new order could arrive."
        )
    return (
        f"{level.capitalize()} stockout risk: in {p * 100:.0f}% of {N_SAMPLES:,} simulated demand paths, "
        f"the {stock:,} units in stock{arriving_text} run out within the next {lead_time} days, "
        f"before a new order could arrive. {cover_text[0].upper() + cover_text[1:]}."
    )


# ---------- dead stock ----------


def fast_sellers(units_by_product: dict[int, float], share: float = FAST_SELLER_SHARE) -> set[int]:
    """The top `share` of products (by units sold, only products that sold anything)."""
    selling = sorted((u, pid) for pid, u in units_by_product.items() if u > 0)
    if not selling:
        return set()
    k = max(1, math.ceil(len(selling) * share))
    return {pid for _, pid in selling[-k:]}


def bundle_partner(product_id: int, rules: Iterable[dict], fast: set[int]) -> dict | None:
    """The strongest one-to-one association rule linking the product with a fast seller,
    in either direction. Rules: dicts with antecedent_ids, consequent_ids, lift,
    confidence and support."""
    best = None
    for r in rules:
        a, c = list(r["antecedent_ids"]), list(r["consequent_ids"])
        if len(a) != 1 or len(c) != 1:
            continue
        if a[0] == product_id:
            other = c[0]
        elif c[0] == product_id:
            other = a[0]
        else:
            continue
        if other not in fast or other == product_id:
            continue
        if best is None or r["lift"] > best["lift"]:
            best = {"product_id": int(other), "lift": float(r["lift"]), "confidence": float(r["confidence"]),
                    "support": float(r["support"])}
    return best


def dead_stock_action(status: str, partner: dict | None) -> str | None:
    """DEAD: bundle it with a fast seller if there is a partner, else discount it.
    OVERSTOCKED (still selling): stop reordering until the cover comes down."""
    if status == "DEAD":
        return "BUNDLE" if partner else "DISCOUNT"
    if status == "OVERSTOCKED":
        return "STOP_REORDERING"
    return None


def excess_units(stock: int, forecast_30: float) -> float:
    """Stock beyond what the next 30 days are expected to sell."""
    return max(0.0, stock - forecast_30)


def explain_dead_stock(action: str, status: str, stock: int, days_since_sale: int | None,
                       forecast_30: float, value: float, partner_name: str | None = None) -> str:
    since = "it has never sold in this timeline" if days_since_sale is None else f"last sold {days_since_sale} days ago"
    base = (
        f"{stock:,} units in stock ({'no demand in the last 90 open days' if status == 'DEAD' else 'more than 90 days of cover'}; "
        f"{since}); the next 30 days are forecast to sell {forecast_30:,.0f}. About £{value:,.2f} is tied up (synthetic cost)."
    )
    if action == "BUNDLE":
        return f"Bundle with {partner_name}: customers often buy them together and it sells fast. " + base
    if action == "DISCOUNT":
        return "Discount it to free the cash: " + base + " No fast-selling bundle partner was found."
    return "Stop reordering until the stock comes down: " + base


# ---------- newsvendor ----------


def holding_cost_per_unit(unit_cost: float, holding_rate: float, period_days: int) -> float:
    """Cost of keeping one unit in stock for the period (annual rate x days / 365)."""
    return unit_cost * holding_rate * period_days / 365


def critical_ratio(price: float, unit_cost: float, holding_over_period: float) -> float:
    """Cu / (Cu + Co): Cu = margin lost per unit short, Co = holding cost per unit left
    over (leftovers carry over, so they are not written off)."""
    cu = max(price - unit_cost, 0.0)
    co = max(holding_over_period, 0.0)
    if cu <= 0:
        return 0.0
    return cu / (cu + co)


def newsvendor_quantity(ratio: float, demand_totals: np.ndarray, available: float) -> dict:
    """Stock up to the `ratio` quantile of total demand over the period, minus the stock
    already available. The quantile uses the 'higher' method: never round down."""
    totals = np.asarray(demand_totals, dtype=float)
    if totals.size == 0 or ratio <= 0:
        return {"critical_ratio": ratio, "target_stock": 0.0, "order_quantity": 0}
    target = float(np.quantile(totals, min(ratio, 1.0), method="higher"))
    q = max(0, math.ceil(target - available - 1e-9))
    return {"critical_ratio": ratio, "target_stock": target, "order_quantity": int(q)}
