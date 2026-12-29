"""Synthetic demand for forecasting tests, and a small, fast pipeline config."""

from datetime import date

import numpy as np
import pandas as pd

from app.ml import calendar
from app.ml.forecast import DEFAULT_LGBM, ForecastConfig

FAST_CONFIG = ForecastConfig(
    num_boost_round=25,
    min_history=28,
    min_residuals=10,
    lgbm={**DEFAULT_LGBM, "num_threads": 2, "min_data_in_leaf": 20},
)

WEEKDAY_FACTOR = [1.3, 1.1, 1.0, 1.2, 0.8, 0.0, 0.6]  # Mon..Sun (Saturday closed)


def synthetic_daily(start: date, end: date, kinds: dict[int, str], seed: int = 0):
    """Daily demand on planned-open days for products of the given kinds.

    Returns (daily, closed_days): daily has product_id, day, units, revenue.
    """
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    closed = [d.date() for d in days if calendar.planned_closed(d.date())]
    open_days = [d for d in days if d.date() not in set(closed)]
    rows = []
    for pid, kind in kinds.items():
        for d in open_days:
            f = WEEKDAY_FACTOR[d.day_of_week]
            if kind == "fast":
                u = rng.poisson(50 * f)
            elif kind == "slow":
                u = rng.poisson(8 * f)
            elif kind == "intermittent":
                u = rng.poisson(30) if rng.random() < 0.25 else 0
            elif kind == "constant":
                u = 10
            else:
                raise ValueError(kind)
            if u:
                rows.append((pid, d, float(u), float(u) * 2.0))
    daily = pd.DataFrame(rows, columns=["product_id", "day", "units", "revenue"])
    return daily, closed
