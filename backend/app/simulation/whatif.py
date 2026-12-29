"""What-if simulator (Phase 5): compare order quantities for one product with Monte Carlo.

Pure: no database. The service (services/whatif_service.py) gathers the forecast
and the product's numbers, then calls run().

For each of N_SAMPLES demand paths over the planning period:
  - day by day, arrivals first (existing purchase orders on their promised day, and
    the new order after the lead time), then demand filled up to the stock on hand;
    the rest is lost. These are the replay engine's rules (simulation/engine.py),
    vectorised over the paths (decisions.run_stock).
  - holding cost = closing stock x unit cost x annual rate / 365, every day.
  - profit = revenue - cost of the units sold - holding cost. Leftover units carry
    over to the next period, so they are not written off, but their holding cost is
    counted and the money spent on them is shown as capital invested.

The newsvendor option orders up to the critical-ratio quantile of total demand
over the period: Cu = price - cost (margin lost per unit short), Co = holding cost
of one unit over the period (decisions.critical_ratio).
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from app.services import decisions

SCENARIOS = {"pessimistic": -0.20, "expected": 0.0, "optimistic": 0.20}
MAX_OPTIONS = 4
HISTOGRAM_BINS = 24


def _summary(x: np.ndarray) -> dict:
    return {
        "mean": float(x.mean()),
        "p10": float(np.quantile(x, 0.1)),
        "p90": float(np.quantile(x, 0.9)),
    }


def evaluate_option(
    demand: np.ndarray,
    quantity: int,
    *,
    stock: float,
    arrivals: Sequence[float],
    lead_time: int,
    price: float,
    unit_cost: float,
    holding_rate: float,
) -> dict:
    """Results of ordering `quantity` today, over demand paths of shape (n, days)."""
    n, days = demand.shape
    arr = np.asarray(arrivals, dtype=float).copy()
    start = float(stock)
    if quantity > 0:
        if lead_time <= 0:
            start += quantity
        elif lead_time <= days:
            arr[lead_time - 1] += quantity
        # An order that arrives after the period doesn't help within it.
    r = decisions.run_stock(demand, start, arr)
    revenue = r["sold"] * price
    cogs = r["sold"] * unit_cost
    holding = r["closing"].sum(axis=1) * unit_cost * holding_rate / 365
    profit = revenue - cogs - holding
    return {
        "quantity": int(quantity),
        "arrives_in_period": quantity == 0 or lead_time <= days,
        "revenue": _summary(revenue),
        "gross_profit": _summary(profit),
        "stockout_probability": float(r["ran_out"].mean()),
        "expected_lost_units": float(r["lost"].mean()),
        "expected_sold_units": float(r["sold"].mean()),
        "expected_leftover_units": float(r["closing"][:, -1].mean()),
        "holding_cost": float(holding.mean()),
        "capital_invested": float(quantity * unit_cost),
        "fill_rate": float(r["sold"].sum() / max(demand.sum(), 1e-9)),
        "_profit_samples": profit,
    }


def run(
    demand: np.ndarray,
    quantities: Sequence[int],
    *,
    stock: float,
    arrivals: Sequence[float],
    lead_time: int,
    price: float,
    unit_cost: float,
    holding_rate: float,
) -> dict:
    """Every option plus the newsvendor recommendation, and a shared profit histogram."""
    if not 1 <= len(quantities) <= MAX_OPTIONS:
        raise ValueError(f"Give between 1 and {MAX_OPTIONS} order quantities.")
    n, days = demand.shape
    kw = dict(stock=stock, arrivals=arrivals, lead_time=lead_time, price=price,
              unit_cost=unit_cost, holding_rate=holding_rate)

    holding_unit = decisions.holding_cost_per_unit(unit_cost, holding_rate, days)
    ratio = decisions.critical_ratio(price, unit_cost, holding_unit)
    available = float(stock) + float(np.sum(arrivals))
    nv = decisions.newsvendor_quantity(ratio, demand.sum(axis=1), available)

    options = [{**evaluate_option(demand, int(q), **kw), "label": f"Order {int(q):,}", "is_newsvendor": False}
               for q in quantities]
    options.append({**evaluate_option(demand, nv["order_quantity"], **kw),
                    "label": f"Newsvendor: order {nv['order_quantity']:,}", "is_newsvendor": True})

    samples = [o.pop("_profit_samples") for o in options]
    lo = float(min(s.min() for s in samples))
    hi = float(max(s.max() for s in samples))
    if hi <= lo:
        hi = lo + 1.0
    edges = np.linspace(lo, hi, HISTOGRAM_BINS + 1)
    for o, s in zip(options, samples):
        counts, _ = np.histogram(s, bins=edges)
        o["profit_histogram"] = (counts / len(s)).round(4).tolist()

    totals = demand.sum(axis=1)
    return {
        "samples": int(n),
        "days": int(days),
        "demand_total": _summary(totals),
        "newsvendor": {
            **nv,
            "underage_cost": max(price - unit_cost, 0.0),
            "overage_cost": holding_unit,
            "available_stock": available,
        },
        "histogram_edges": edges.round(2).tolist(),
        "options": options,
    }


def scenario_multiplier(scenario: str, custom_pct: float | None = None) -> float:
    """Demand multiplier: pessimistic -20%, expected 0, optimistic +20%, or custom %."""
    if scenario == "custom":
        if custom_pct is None:
            raise ValueError("A custom scenario needs a percentage.")
        return 1.0 + custom_pct / 100.0
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown scenario: {scenario}")
    return 1.0 + SCENARIOS[scenario]
