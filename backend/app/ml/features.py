"""Feature engineering for demand forecasting. Pure: no database, no clock.

The pipeline works on a PANEL: one row per product per OPEN day, from the
product's first sale to the cutoff, with that day's demand (units, zero-filled).
Closed days are not rows, so "lag 7" means 7 open days back and a closed day is
never mistaken for a day nobody bought.

add_state_features() adds, to every panel row, what was known at the end of that
day: lags, rolling means and spreads, level, share of zero days, price, the
same-weekday average and the SBA (Croston) estimate. Every one of them looks
only BACKWARD (shift, rolling, cumulative, forward-fill within a product), so the
features of a row never depend on later rows. That is what makes the pipeline
leak-free: tests compute features on data cut at a date and on the full data and
check that the rows up to that date are identical.

A forecast is DIRECT: from an origin row (the last known day) it predicts each
target day origin+h straight away, with h as a feature. Nothing predicted is fed
back in as an input.
"""

from collections.abc import Iterable
from datetime import date

import numpy as np
import pandas as pd

from app.ml import calendar

LAGS = (1, 7, 14, 28)  # lag_k = demand on the k-th most recent open day (lag_1 = the origin day)
WINDOWS = (7, 14, 28)  # rolling means and spreads over the last w open days
LEVEL_WINDOW = 90  # the product's sales level
GROUP_WINDOW = 180  # share of zero days and average demand, for product groups
PRICE_SHORT, PRICE_LONG = 28, 90
SAME_WEEKDAY_COUNT = 4  # same-weekday average over the last 4 such open days
SBA_ALPHA = 0.1
MIN_SCALE = 0.5  # units/day; floor for the per-product scale
MAX_H_FEATURE = 30  # horizons beyond this are fed to the model as 30

SCALED = [f"lag_{k}" for k in LAGS] + [f"mean_{w}" for w in WINDOWS] + [f"std_{w}" for w in WINDOWS] + [
    "same_weekday_mean",
]
FEATURES = SCALED + [
    "h",
    "level_90",
    "zero_share_180",
    "days_since_sale",
    "history",
    "price_28",
    "price_change",
    "dow",
    "month",
    "week_of_year",
    "days_to_christmas",
    "pre_christmas",
    "near_bank_holiday",
    "category_id",
]
CATEGORICAL = ["category_id"]


def to_day(value) -> pd.Timestamp:
    return pd.Timestamp(value).normalize()


# ---------- the panel ----------


def build_panel(daily: pd.DataFrame, closed_days: Iterable[date], cutoff: date) -> pd.DataFrame:
    """Open-day panel up to and including `cutoff`.

    daily: product_id, day, units, revenue (one row per product and day with demand).
    closed_days: past days the shop was closed.
    Rows after the cutoff in `daily` are ignored (defensive: callers already filter).
    """
    cutoff_ts = to_day(cutoff)
    d = daily.loc[pd.to_datetime(daily["day"]) <= cutoff_ts].copy()
    cols = ["product_id", "day", "units", "revenue"]
    if d.empty:
        return pd.DataFrame(columns=cols).astype({"units": float, "revenue": float})
    d["day"] = pd.to_datetime(d["day"]).dt.normalize()
    all_days = pd.date_range(d["day"].min(), cutoff_ts, freq="D")
    closed = pd.DatetimeIndex(pd.to_datetime(list(closed_days))).normalize() if closed_days else None
    open_days = all_days if closed is None or closed.empty else all_days[~all_days.isin(closed)]

    first = d.groupby("product_id")["day"].min()
    parts = []
    for pid, first_day in first.items():
        days = open_days[open_days >= first_day]
        parts.append(pd.DataFrame({"product_id": pid, "day": days}))
    panel = pd.concat(parts, ignore_index=True)
    agg = d.groupby(["product_id", "day"], as_index=False)[["units", "revenue"]].sum()
    panel = panel.merge(agg, on=["product_id", "day"], how="left")
    panel[["units", "revenue"]] = panel[["units", "revenue"]].fillna(0.0).astype(float)
    return panel.sort_values(["product_id", "day"], ignore_index=True)


def sba_path(units: np.ndarray, alpha: float = SBA_ALPHA) -> np.ndarray:
    """Croston's method with the Syntetos-Boylan correction, run along a series.

    Element i is the per-period forecast made at the end of period i, from
    periods 0..i only. Before the first demand the estimate is 0.
    """
    out = np.zeros(len(units), dtype=float)
    size = interval = None
    gap = 1  # periods since the last demand, counting the current one
    for i, y in enumerate(units):
        if y > 0:
            if size is None:
                size, interval = float(y), float(gap)
            else:
                size += alpha * (y - size)
                interval += alpha * (gap - interval)
            gap = 1
        else:
            gap += 1
        out[i] = (1 - alpha / 2) * size / interval if size is not None else 0.0
    return out


def add_state_features(panel: pd.DataFrame, categories: pd.Series | None = None) -> pd.DataFrame:
    """What was known at the end of each panel row's day (see module docstring).

    categories: product_id -> category_id (optional; missing becomes -1).
    """
    p = panel.sort_values(["product_id", "day"], ignore_index=True).copy()
    if p.empty:
        for col in FEATURES + ["mean_180", "sba", "scale"]:
            p[col] = pd.Series(dtype=float)
        return p
    g = p.groupby("product_id", sort=False)
    units = p["units"]

    def roll(series: pd.Series, window: int, how: str) -> pd.Series:
        return series.groupby(p["product_id"], sort=False).transform(
            lambda s: getattr(s.rolling(window, min_periods=1), how)()
        )

    for k in LAGS:
        p[f"lag_{k}"] = g["units"].shift(k - 1)
    for w in WINDOWS:
        p[f"mean_{w}"] = roll(units, w, "mean")
        p[f"std_{w}"] = roll(units, w, "std").fillna(0.0)
    p["level_90"] = roll(units, LEVEL_WINDOW, "mean")
    p["mean_180"] = roll(units, GROUP_WINDOW, "mean")
    p["zero_share_180"] = roll((units == 0).astype(float), GROUP_WINDOW, "mean")
    p["history"] = g.cumcount() + 1

    t = p["history"].astype(float)
    last_sale = t.where(units > 0).groupby(p["product_id"], sort=False).ffill()
    p["days_since_sale"] = (t - last_sale).fillna(t)

    rev, qty = p["revenue"], units
    p28 = roll(rev, PRICE_SHORT, "sum") / roll(qty, PRICE_SHORT, "sum").replace(0, np.nan)
    p90 = roll(rev, PRICE_LONG, "sum") / roll(qty, PRICE_LONG, "sum").replace(0, np.nan)
    p["price_28"] = p28.groupby(p["product_id"], sort=False).ffill()
    p["price_90"] = p90.groupby(p["product_id"], sort=False).ffill()
    p["price_change"] = (p["price_28"] / p["price_90"] - 1.0).fillna(0.0)

    # Same-weekday average: for each weekday, the mean of the last few such open days,
    # carried forward so every row knows the latest value for all seven weekdays.
    dow = p["day"].dt.day_of_week
    for d in range(7):
        mask = dow == d
        col = pd.Series(np.nan, index=p.index)
        col[mask] = (
            p.loc[mask, "units"]
            .groupby(p.loc[mask, "product_id"], sort=False)
            .transform(lambda s: s.rolling(SAME_WEEKDAY_COUNT, min_periods=1).mean())
        )
        p[f"sw_{d}"] = col.groupby(p["product_id"], sort=False).ffill()

    p["sba"] = np.concatenate([sba_path(s.to_numpy()) for _, s in g["units"]])
    p["scale"] = p["level_90"].clip(lower=MIN_SCALE)
    if categories is not None:
        p["category_id"] = p["product_id"].map(categories).fillna(-1).astype(int)
    else:
        p["category_id"] = -1
    return p


# ---------- target days ----------


def calendar_frame(days: Iterable) -> pd.DataFrame:
    """Calendar features of target days, and whether each is planned closed."""
    idx = pd.DatetimeIndex(pd.to_datetime(pd.Series(list(days))).drop_duplicates()).normalize()
    rows = []
    for ts in idx:
        d = ts.date()
        rows.append(
            {
                "target_day": ts,
                "dow": d.weekday(),
                "month": d.month,
                "week_of_year": d.isocalendar()[1],
                "days_to_christmas": calendar.days_until_christmas(d),
                "pre_christmas": int(calendar.is_pre_christmas(d)),
                "near_bank_holiday": int(calendar.near_bank_holiday(d)),
                "is_closed": calendar.planned_closed(d),
            }
        )
    return pd.DataFrame(rows)


def expand(origins: pd.DataFrame, target_days: pd.DataFrame) -> pd.DataFrame:
    """Pair each origin row with target days.

    target_days: product_id, target_day (the days to forecast for each product).
    The horizon h is counted in calendar days from the origin row's day.
    """
    t = origins.merge(target_days, on="product_id", how="inner")
    t["h"] = (t["target_day"] - t["day"]).dt.days
    return t[t["h"] >= 1].reset_index(drop=True)


def training_targets(origins: pd.DataFrame, max_h: int) -> pd.DataFrame:
    """Target days origin+1 .. origin+max_h for every origin row (one origin per row)."""
    n = len(origins)
    reps = np.repeat(np.arange(n), max_h)
    t = origins.iloc[reps].reset_index(drop=True)
    t["h"] = np.tile(np.arange(1, max_h + 1), n)
    t["target_day"] = t["day"] + pd.to_timedelta(t["h"], unit="D")
    return t


def model_matrix(rows: pd.DataFrame) -> pd.DataFrame:
    """The LightGBM input for target rows that already carry origin features.

    Adds calendar features of the target day, picks the same-weekday average for
    the target's weekday, and scales demand-like features by the product's scale.
    """
    cal = calendar_frame(rows["target_day"].unique())
    r = rows.merge(cal.drop(columns=["is_closed"]), on="target_day", how="left")
    sw = r[[f"sw_{d}" for d in range(7)]].to_numpy()
    r["same_weekday_mean"] = sw[np.arange(len(r)), r["dow"].to_numpy()]
    X = pd.DataFrame(index=r.index)
    for col in FEATURES:
        if col in SCALED:
            X[col] = r[col] / r["scale"]
        elif col == "h":
            X[col] = r["h"].clip(upper=MAX_H_FEATURE)
        else:
            X[col] = r[col]
    # Integer codes, declared categorical to LightGBM by name (stable across runs).
    X["category_id"] = X["category_id"].astype(int)
    return X.astype({c: float for c in FEATURES if c != "category_id"})
