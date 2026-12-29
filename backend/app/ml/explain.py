"""Explaining LightGBM forecasts with SHAP, in plain words.

For each product and horizon (7, 14, 30 days) the SHAP values of the forecast's
open days are averaged, grouped into understandable drivers ("demand in the last
few days", "time of year", ...), and turned into sentences.

The model predicts demand divided by the product's scale (its 90-day level):
- with the l1 loss the output is additive, so each driver is converted to units
  per day by multiplying by the scale;
- with the tweedie loss the output is on a log scale, so drivers multiply the
  forecast and are reported as percentages.
Pure apart from SHAP itself: no database.
"""

import numpy as np
import pandas as pd
import shap

from app.core import business
from app.ml.features import FEATURES, model_matrix

HORIZONS = (7, 14, 30)
TOP_DRIVERS = 5

DRIVERS: dict[str, tuple[str, ...]] = {
    "recent_days": ("lag_1", "lag_7", "mean_7"),
    "recent_weeks": ("lag_14", "lag_28", "mean_14", "mean_28"),
    "level": ("level_90",),
    "volatility": ("std_7", "std_14", "std_28"),
    "weekday": ("dow", "same_weekday_mean"),
    "season": ("month", "week_of_year", "days_to_christmas", "pre_christmas"),
    "bank_holiday": ("near_bank_holiday",),
    "price": ("price_28", "price_change"),
    "category": ("category_id",),
    "intermittency": ("zero_share_180", "days_since_sale"),
    "horizon": ("h",),
    "history": ("history",),
}
_FEATURE_TO_DRIVER = {f: d for d, feats in DRIVERS.items() for f in feats}

BASELINE_REASONS = {
    "moving_average": "the average of the last 28 open days, carried forward",
    "seasonal_naive": "demand on the same weekday last week, repeated",
    "sba": "Croston's method (SBA), which estimates how big and how frequent orders are",
}


def _label(driver: str, ctx: dict) -> str:
    if driver == "recent_days":
        return f"Demand in the last few open days (7-day average {ctx['mean_7']:.1f} a day)"
    if driver == "recent_weeks":
        return f"Demand over the last 2 to 4 weeks (28-day average {ctx['mean_28']:.1f} a day)"
    if driver == "level":
        return f"The product's 90-day sales level ({ctx['level_90']:.1f} a day)"
    if driver == "volatility":
        return "How much daily demand has been swinging"
    if driver == "weekday":
        return "The mix of weekdays in this period"
    if driver == "season":
        return "Time of year" + (" (the pre-Christmas season)" if ctx.get("pre_christmas") else "")
    if driver == "bank_holiday":
        return "Days next to bank holidays"
    if driver == "price":
        change = ctx.get("price_change") or 0.0
        return f"Recent price ({business.currency()} {ctx['price_28']:.2f}, {change:+.0%} against 90 days)"
    if driver == "category":
        return "The product's category"
    if driver == "intermittency":
        return f"How often it has days with no demand ({ctx['zero_share_180']:.0%} of the last 180 open days)"
    if driver == "horizon":
        return "How far ahead the days are"
    return "How long the product has been selling"


def explain_lightgbm(booster, rows: pd.DataFrame, objective: str, horizons=HORIZONS) -> dict[int, dict[int, dict]]:
    """Explanations for LightGBM forecast rows (open days only).

    rows: predict() output rows for products that use LightGBM.
    Returns {product_id: {horizon: explanation}}.
    """
    rows = rows[~rows["is_closed"].astype(bool)].reset_index(drop=True)
    if rows.empty:
        return {}
    X = model_matrix(rows)[FEATURES]
    explainer = shap.TreeExplainer(booster)
    values = np.asarray(explainer.shap_values(X))
    base = float(np.ravel(explainer.expected_value)[0])
    multiplicative = objective == "tweedie"
    scale = rows["scale"].to_numpy()

    drivers = list(DRIVERS)
    idx = {d: [FEATURES.index(f) for f in DRIVERS[d]] for d in drivers}
    by_driver = np.stack([values[:, idx[d]].sum(axis=1) for d in drivers], axis=1)

    out: dict[int, dict[int, dict]] = {}
    for pid, part in rows.groupby("product_id"):
        ctx_row = part.iloc[0]
        ctx = {k: float(ctx_row[k]) if pd.notna(ctx_row[k]) else 0.0
               for k in ("mean_7", "mean_28", "level_90", "price_28", "price_change", "zero_share_180")}
        for h in horizons:
            sel = part[part["lead"] <= h]
            if sel.empty:
                continue
            ii = sel.index.to_numpy()
            ctx["pre_christmas"] = bool(model_matrix(sel)["pre_christmas"].mean() >= 0.5)
            if multiplicative:
                effects = (np.exp(by_driver[ii].mean(axis=0)) - 1.0) * 100.0
                unit, base_value = "percent", float(np.exp(base) * scale[ii].mean())
            else:
                effects = (by_driver[ii] * scale[ii, None]).mean(axis=0)
                unit, base_value = "units_per_day", float(base * scale[ii].mean())
            order = np.argsort(-np.abs(effects))[:TOP_DRIVERS]
            items = []
            for j in order:
                e = float(effects[j])
                if abs(e) < (0.5 if multiplicative else 0.05):
                    continue
                label = _label(drivers[j], ctx)
                direction = "raises" if e > 0 else "lowers"
                amount = f"{abs(e):.0f}%" if multiplicative else f"{abs(e):.1f} units a day"
                items.append({"driver": drivers[j], "label": label, "effect": round(e, 3),
                              "text": f"{label} {direction} the forecast by about {amount}."})
            out.setdefault(int(pid), {})[h] = {
                "model": "lightgbm",
                "unit": unit,
                "base_value": round(base_value, 3),
                "average_p50": round(float(sel["p50"].mean()), 3),
                "drivers": items,
                "summary": (
                    f"Starting from a typical {base_value:.1f} units a day for a product at this level, "
                    f"the model forecasts about {sel['p50'].mean():.1f} units a day over the next {h} days."
                ),
            }
    return out


def explain_baseline(model_name: str, group: str, rows: pd.DataFrame, reason: str | None, horizons=HORIZONS) -> dict[int, dict]:
    """A plain explanation for a product that uses a baseline model."""
    out = {}
    method = BASELINE_REASONS.get(model_name, model_name)
    for h in horizons:
        sel = rows[(rows["lead"] <= h) & ~rows["is_closed"].astype(bool)]
        avg = float(sel["p50"].mean()) if not sel.empty else 0.0
        out[h] = {
            "model": model_name,
            "unit": None,
            "base_value": None,
            "average_p50": round(avg, 3),
            "drivers": [],
            "summary": (
                f"This product is in the {group} group, which uses {method}. "
                f"{(reason or '').rstrip('.')}. That gives about {avg:.1f} units a day over the next {h} days."
            ).replace(" . ", " "),
        }
    return out
