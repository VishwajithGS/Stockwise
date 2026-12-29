"""Walk-forward forecasts for backtesting (Phase 6). Pure: no database.

The ML_ORDER_UP_TO strategy needs, on each review day d, the forecast the live app
would have had at the end of d:

    model     fit() on panel rows up to the latest retrain day r <= d
    forecast  predict() at d from panel rows up to d

Retrain days are every `retrain_every_days` days on a fixed calendar grid
(RETRAIN_EPOCH + k x N), so a forecast for a given day is the same whatever the
backtest period, and cached forecasts can be shared between runs.

The panel holds the whole history once (features are backward-looking only, which
the Phase 4 leakage tests prove), but fit() and predict() are only ever handed rows
on or before their cutoff, and that is checked.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import numpy as np
import pandas as pd

from app.ml import forecast as fc
from app.ml.forecast import ForecastConfig
from app.simulation.backtest import ForecastSet, FutureDataError

RETRAIN_EPOCH = date(2009, 12, 7)  # a Monday before the first data day
HORIZON = 30


def retrain_day(day: date, every: int) -> date:
    """The latest retrain day on or before `day`."""
    return day - timedelta(days=(day - RETRAIN_EPOCH).days % every)


def rows_up_to(state: pd.DataFrame, day: date) -> pd.DataFrame:
    """Panel rows on or before `day`, checked."""
    cut = state[state["day"] <= pd.Timestamp(day)]
    if len(cut) and cut["day"].max() > pd.Timestamp(day):
        raise FutureDataError(f"Panel rows after {day} reached the model.")
    return cut


def forecast_set(bundle: fc.ForecastBundle, state: pd.DataFrame, day: date, horizon: int = HORIZON,
                 cfg: ForecastConfig | None = None) -> ForecastSet:
    if bundle.cutoff > day:
        raise FutureDataError(f"A model trained to {bundle.cutoff} was used on {day}.")
    pred = fc.predict(bundle, rows_up_to(state, day), day, horizon, cfg)
    p50: dict[int, list[float]] = {}
    if len(pred):
        for pid, part in pred.groupby("product_id"):
            part = part.sort_values("target_day")
            if pd.Timestamp(part["target_day"].min()) <= pd.Timestamp(day):
                raise FutureDataError("A forecast target on or before the forecast day.")
            p50[int(pid)] = [round(float(x), 4) for x in part["p50"].to_numpy()]
    sigma = {int(k): float(v) for k, v in bundle.error_std.items() if int(k) in p50}
    return ForecastSet(forecast_day=day, model_cutoff=bundle.cutoff, p50=p50, sigma=sigma)


class WalkForward:
    """Forecast sets in day order, retraining on the retrain grid. Keeps one model."""

    def __init__(self, state: pd.DataFrame, every: int, cfg: ForecastConfig | None = None,
                 log: Callable[[str], None] | None = None) -> None:
        self.state, self.every = state, every
        self.cfg = cfg or ForecastConfig()
        self.log = log or (lambda _m: None)
        self.bundle: fc.ForecastBundle | None = None
        self.fits = 0

    def forecast(self, day: date) -> ForecastSet:
        r = retrain_day(day, self.every)
        if self.bundle is None or self.bundle.cutoff != r:
            self.log(f"Training the model on data up to {r.isoformat()}")
            try:
                self.bundle = fc.fit(rows_up_to(self.state, r), r, self.cfg)
            except ValueError:
                # No history at all yet: no forecasts (the strategy uses the moving average).
                return ForecastSet(forecast_day=day, model_cutoff=r, p50={}, sigma={})
            self.fits += 1
        return forecast_set(self.bundle, self.state, day, HORIZON, self.cfg)


def to_payload(fs: ForecastSet) -> dict:
    return {"p50": {str(k): v for k, v in fs.p50.items()}, "sigma": {str(k): v for k, v in fs.sigma.items()}}


def from_payload(forecast_day: date, model_cutoff: date, payload: dict) -> ForecastSet:
    return ForecastSet(
        forecast_day=forecast_day,
        model_cutoff=model_cutoff,
        p50={int(k): np.asarray(v, dtype=float) for k, v in payload.get("p50", {}).items()},
        sigma={int(k): float(v) for k, v in payload.get("sigma", {}).items()},
    )
