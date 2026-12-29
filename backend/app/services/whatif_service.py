"""What-if simulator service (Phase 5): gathers one product's numbers and forecast,
then runs the pure Monte Carlo in simulation/whatif.py.

It runs inside the request: 2,000 paths x at most 30 days x 5 options take a few
milliseconds, so it doesn't need a background job (decision 7 of the Phase 5 plan).

Demand paths come from the same sampler as the stockout risk (decisions.sample_demand,
seeded by product), so the same inputs always give the same answer, and the
scenarios scale the *same* paths: comparing pessimistic with optimistic compares
like with like.
"""

from __future__ import annotations

import math

import numpy as np
from sqlalchemy.orm import Session

from app.core import business
from app.core.errors import BadRequestError, NotFoundError
from app.models.product import Product
from app.services import decision_inputs, decision_service, decisions, settings_service
from app.simulation import whatif

DEFAULT_PERIOD_DAYS = 14
MIN_PERIOD_DAYS = 7
MAX_PERIOD_DAYS = decision_inputs.HORIZON  # forecasts reach 30 days
NO_SUPPLIER_LEAD_TIME = 7


def _load(db: Session, product_id: int):
    product = db.get(Product, product_id)
    if product is None:
        raise NotFoundError("Product not found.")
    if not product.is_active:
        raise BadRequestError("This product is inactive.", code="product_inactive")
    inputs = decision_inputs.load(db, [product_id])
    demand = inputs.demand.get(product_id)
    if demand is None or inputs.products.empty:
        raise BadRequestError("No demand estimate for this product yet.", code="no_demand")
    return product, inputs, demand, inputs.products.iloc[0]


def _supplier_lead_time(row) -> tuple[int, bool]:
    avg = row["avg_lead_time_days"]
    if row["supplier_id"] is None or avg is None or (isinstance(avg, float) and math.isnan(avg)):
        return NO_SUPPLIER_LEAD_TIME, False
    return decisions.lead_time_days(float(avg)), True


def _demand_info(inputs, demand) -> dict:
    return {
        "source": demand.source,
        "group": demand.group,
        "model_name": demand.model_name,
        "forecast_date": inputs.forecast_date,
        "avg_daily": round(demand.avg_daily(), 2),
        "error_correlation": round(float(demand.rho), 3),
    }


def defaults(db: Session, product_id: int) -> dict:
    """The form's starting values: today's numbers for the product and a few
    quantities worth comparing (nothing, the reorder engine's suggestion, 50% more)."""
    product, inputs, demand, row = _load(db, product_id)
    lead, has_supplier = _supplier_lead_time(row)
    results = decision_service.compute(inputs)
    reorder = results[0]["reorder"] if results else None
    suggested = reorder["breakdown"]["order_quantity"] if reorder else 0
    if suggested <= 0:
        suggested = math.ceil(demand.over(DEFAULT_PERIOD_DAYS))
    quantities = sorted({0, int(suggested), int(math.ceil(suggested * 1.5))})
    rate = settings_service.get_settings(db).holding_cost_rate
    return {
        "product": {"id": product.id, "sku": product.sku, "name": product.name,
                    "is_forecast_product": product.is_forecast_product},
        "today": inputs.today,
        "current_stock": int(row["current_stock"]),
        "on_order": int(inputs.on_order.get(product_id, 0)),
        "lead_time_days": lead,
        "lead_time_from_supplier": has_supplier,
        "supplier_name": row["supplier_name"] if has_supplier else None,
        "unit_cost": round(float(row["unit_cost"]), 2),
        "unit_cost_is_synthetic": bool(row["is_synthetic_cost"]),
        "unit_price": round(float(row["unit_price"]), 2),
        "holding_cost_rate": float(rate),
        "period_days": DEFAULT_PERIOD_DAYS,
        "min_period_days": MIN_PERIOD_DAYS,
        "max_period_days": MAX_PERIOD_DAYS,
        "quantities": quantities,
        "reorder_quantity": reorder["breakdown"]["order_quantity"] if reorder else None,
        "scenarios": {k: round(v * 100) for k, v in whatif.SCENARIOS.items()},
        "samples": decisions.N_SAMPLES,
        "demand": _demand_info(inputs, demand),
        "currency": business.currency(),
    }


def run(db: Session, req) -> dict:
    """Simulate every option in `req` (a WhatIfRequest)."""
    product, inputs, demand, row = _load(db, req.product_id)
    lead_default, _ = _supplier_lead_time(row)
    lead = req.lead_time_days if req.lead_time_days is not None else lead_default
    cost = req.unit_cost if req.unit_cost is not None else float(row["unit_cost"])
    price = req.unit_price if req.unit_price is not None else float(row["unit_price"])
    rate = (req.holding_cost_rate if req.holding_cost_rate is not None
            else float(settings_service.get_settings(db).holding_cost_rate))
    try:
        multiplier = whatif.scenario_multiplier(req.scenario, req.custom_pct)
    except ValueError as exc:
        raise BadRequestError(str(exc), code="invalid_scenario") from exc

    days = req.period_days
    paths = demand.sample(days, seed=decisions.SEED + product.id)
    if paths.shape[1] < days:  # a forecast shorter than the period: repeat its average day
        extra = np.repeat(paths.mean(axis=1, keepdims=True), days - paths.shape[1], axis=1)
        paths = np.concatenate([paths, extra], axis=1)
    paths = np.clip(np.rint(paths * multiplier), 0, None)

    arrivals = np.zeros(days)
    for day, qty in inputs.arrivals.get(product.id, []):
        offset = (day - inputs.today).days
        if 1 <= offset <= days:
            arrivals[offset - 1] += qty

    stock = int(row["current_stock"])
    try:
        result = whatif.run(paths, req.quantities, stock=stock, arrivals=arrivals, lead_time=lead,
                            price=price, unit_cost=cost, holding_rate=rate)
    except ValueError as exc:
        raise BadRequestError(str(exc), code="invalid_options") from exc

    cost_synthetic = req.unit_cost is None and bool(row["is_synthetic_cost"])
    assumptions = [
        f"{decisions.N_SAMPLES:,} demand paths over {days} days, drawn from "
        + ("the forecast's p10–p90 range" if demand.source == decisions.DEMAND_FORECAST
           else "the 28-open-day moving average and its spread (no forecast for this product)")
        + f", with errors on nearby days linked (correlation {demand.rho:.2f}).",
        f"Demand scenario: {req.scenario}" + (f" ({multiplier - 1:+.0%})" if multiplier != 1 else "")
        + "; the same paths are scaled, so scenarios compare like with like.",
        f"The new order arrives after {lead} day(s)" + (" (today)" if lead <= 0 else "")
        + "; purchase orders already ordered arrive on their promised dates (overdue ones tomorrow).",
        "Each day: deliveries first, then demand filled from stock; what can't be filled is lost.",
        f"Holding cost: {rate:.0%} a year of the unit cost, charged on every unit left at the end of each day.",
        "Gross profit = revenue − cost of units sold − holding cost. Leftover stock carries over "
        "(it isn't written off); the money spent on it shows as capital invested.",
        "Newsvendor: orders up to the critical-ratio quantile of demand, Cu / (Cu + Co), "
        "with Cu = price − cost and Co = holding cost of one unit over the period.",
        "Demand is estimated from sales in the dataset, so it is understated wherever the shop ran out.",
    ]
    if cost_synthetic:
        assumptions.insert(4, "The unit cost is synthetic (made up from the price and a category margin).")

    return {
        "product": {"id": product.id, "sku": product.sku, "name": product.name},
        "today": inputs.today,
        "inputs": {
            "quantities": list(req.quantities),
            "period_days": days,
            "scenario": req.scenario,
            "demand_multiplier": round(multiplier, 4),
            "lead_time_days": lead,
            "unit_cost": round(cost, 2),
            "unit_cost_is_synthetic": cost_synthetic,
            "unit_price": round(price, 2),
            "holding_cost_rate": rate,
            "current_stock": stock,
            "arriving_units": int(arrivals.sum()),
        },
        "demand": _demand_info(inputs, demand),
        **result,
        "assumptions": assumptions,
        "currency": business.currency(),
        "seed": decisions.SEED + product.id,
    }
