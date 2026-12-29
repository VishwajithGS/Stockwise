"""Demand forecasting models and the training pipeline. Pure: no database, no clock.

Models (all predict units per day for a target day):
  moving_average  mean of the last 28 open days, flat into the future
  seasonal_naive  demand on the same weekday last week (repeating the last known
                  week beyond 7 days; one more week back when that day was closed)
  sba             Croston's method with the Syntetos-Boylan correction, for
                  intermittent demand
  lightgbm        one global, direct, multi-horizon gradient boosting model for
                  all forecast products (see features.py)

fit(state, cutoff) trains as of a cutoff using rows up to it only:
  1. Products are put in groups from their history up to the cutoff
     (new / intermittent / fast / slow).
  2. Inner validation: at origins 30 and 60 days before the cutoff, every model
     forecasts the next 30 days (LightGBM is trained on data up to that origin,
     once per candidate loss), and is scored against what happened, all within
     the cutoff.
  3. Choices are made on WEEKLY WAPE: per product, forecasts and actuals are
     summed over each week ahead (days 1-7, 8-14, 15-21, 22-28) before taking
     sum|error| / sum actual. Daily WAPE rewards forecasting the daily median,
     which for lumpy demand is far below the mean (validation showed a -47%
     bias); ordering decisions use demand summed over days, so weekly totals are
     what matters. LightGBM's loss is the one with the lower weekly WAPE; then
     each group gets the model with the lowest weekly WAPE. Groups where LightGBM
     does not help fall back to the best baseline. New products always use the
     moving average. Daily WAPE, MAE and bias are still reported.
  4. Uncertainty: the 10th and 90th percentiles of validation errors (scaled by
     each product's level) per group and horizon window give p10 and p90 around
     p50. Each product's daily error spread is kept for safety stock (Phase 5).
  5. The final LightGBM model is trained on everything up to the cutoff.
predict(bundle, state, cutoff) forecasts the days after the cutoff.
"""

import math
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

import lightgbm as lgb
import numpy as np
import pandas as pd

from app.ml.features import CATEGORICAL, FEATURES, calendar_frame, expand, model_matrix, to_day, training_targets

MODELS = ("moving_average", "seasonal_naive", "sba", "lightgbm")
BASELINES = ("moving_average", "seasonal_naive", "sba")
GROUPS = ("fast", "slow", "intermittent", "new")
BUCKETS = (("1-7", 1, 7), ("8-14", 8, 14), ("15-30", 15, 10_000))

DEFAULT_LGBM = {
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_data_in_leaf": 100,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "seed": 42,
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 4,
    "verbose": -1,
}

ProgressFn = Callable[[str], None]


@dataclass(frozen=True)
class ForecastConfig:
    horizon: int = 30
    origin_step: int = 3  # sample a training origin every 3rd open day
    min_history: int = 56  # open days of history needed to be a training origin (and not "new")
    inner_folds: int = 2
    inner_gap: int = 30  # calendar days between inner validation origins
    objectives: tuple[str, ...] = ("l1", "tweedie")
    num_boost_round: int = 300
    intermittent_zero_share: float = 0.30
    fast_level: float = 40.0  # units per open day, average over the last 180 open days
    min_val_history: int = 7  # open days of history for a validation origin
    quantiles: tuple[float, float] = (0.10, 0.90)
    min_residuals: int = 30
    default_band: tuple[float, float] = (-0.5, 0.5)  # in scale units, when nothing to learn from
    lgbm: dict = field(default_factory=lambda: dict(DEFAULT_LGBM))

    def as_dict(self) -> dict:
        d = asdict(self)
        d["objectives"] = list(self.objectives)
        d["quantiles"] = list(self.quantiles)
        d["default_band"] = list(self.default_band)
        return d


# ---------- metrics ----------


def error_sums(actual: pd.Series, pred: pd.Series) -> dict:
    """Additive sums, so metrics over several folds or groups can be combined exactly."""
    a = actual.to_numpy(dtype=float)
    p = pred.to_numpy(dtype=float)
    return {
        "n": int(len(a)),
        "actual": float(a.sum()),
        "abs_error": float(np.abs(p - a).sum()),
        "error": float((p - a).sum()),
    }


def metrics_from_sums(s: dict) -> dict:
    """WAPE = sum|error| / sum actual; MAE = mean |error|; bias = sum error / sum actual
    (positive = over-forecasting). None when undefined."""
    n, actual = s.get("n", 0), s.get("actual", 0.0)
    return {
        "n": n,
        "actual_units": round(actual, 2),
        "wape": round(s["abs_error"] / actual, 4) if actual > 0 else None,
        "mae": round(s["abs_error"] / n, 4) if n else None,
        "bias": round(s["error"] / actual, 4) if actual > 0 else None,
    }


def add_sums(*sums: dict) -> dict:
    out = {"n": 0, "actual": 0.0, "abs_error": 0.0, "error": 0.0}
    for s in sums:
        for k in out:
            out[k] += s.get(k, 0)
    return out


def wape(actual, pred) -> float | None:
    return metrics_from_sums(error_sums(pd.Series(actual), pd.Series(pred)))["wape"]


WEEKS_AHEAD = 4


def weekly_totals(rows: pd.DataFrame, pred_col: str, keys=("fold", "product_id")) -> pd.DataFrame:
    """Actual and forecast summed per product and week ahead (lead 1-7, 8-14, ...)."""
    r = rows[rows["lead"] <= 7 * WEEKS_AHEAD]
    week = (r["lead"] - 1) // 7
    by = [r[k] for k in keys if k in r] + [week]
    return r.groupby(by)[["y_units", pred_col]].sum().reset_index(drop=True)


def weekly_sums(rows: pd.DataFrame, pred_col: str) -> dict:
    t = weekly_totals(rows, pred_col)
    return error_sums(t["y_units"], t[pred_col])


def weekly_wape(rows: pd.DataFrame, pred_col: str) -> float | None:
    return metrics_from_sums(weekly_sums(rows, pred_col))["wape"]


def bucket_of(lead: pd.Series) -> pd.Series:
    out = pd.Series("15-30", index=lead.index, dtype=object)
    for name, lo, hi in BUCKETS:
        out[(lead >= lo) & (lead <= hi)] = name
    return out


# ---------- product groups ----------


def classify(rows: pd.DataFrame, cfg: ForecastConfig) -> pd.Series:
    """Group of each row's product, from features known at that row's day."""
    g = pd.Series("slow", index=rows.index, dtype=object)
    g[rows["mean_180"] >= cfg.fast_level] = "fast"
    g[rows["zero_share_180"] >= cfg.intermittent_zero_share] = "intermittent"
    g[rows["history"] < cfg.min_history] = "new"
    return g


def last_rows(state: pd.DataFrame, day) -> pd.DataFrame:
    """Each product's latest panel row on or before `day` (its origin for a forecast at `day`)."""
    s = state[state["day"] <= to_day(day)]
    if s.empty:
        return s
    return s.loc[s.groupby("product_id")["day"].idxmax()].reset_index(drop=True)


# ---------- baselines ----------


def baseline_predictions(t: pd.DataFrame, state: pd.DataFrame) -> pd.DataFrame:
    """Baseline forecasts for target rows that carry origin features (day = origin day)."""
    out = pd.DataFrame(index=t.index)
    out["moving_average"] = t["mean_28"].fillna(0.0)
    out["sba"] = t["sba"].fillna(0.0)

    lookup = state.set_index(["product_id", "day"])["units"]
    sn = pd.Series(np.nan, index=t.index)
    k0 = np.ceil(t["h"] / 7).astype(int).clip(lower=1)
    for extra in range(4):
        need = sn.isna()
        if not need.any():
            break
        cand = t.loc[need, "target_day"] - pd.to_timedelta(7 * (k0[need] + extra), unit="D")
        ok = cand <= t.loc[need, "day"]  # never look past the origin
        keys = pd.MultiIndex.from_arrays([t.loc[need, "product_id"], cand])
        vals = pd.Series(lookup.reindex(keys).to_numpy(), index=cand.index)
        sn[need] = vals.where(ok)
    out["seasonal_naive"] = sn.fillna(t["mean_28"]).fillna(0.0)
    return out


# ---------- LightGBM ----------


def training_rows(state: pd.DataFrame, cutoff, cfg: ForecastConfig) -> pd.DataFrame:
    """(origin, target) training rows whose origin AND target are on or before the cutoff."""
    cutoff_ts = to_day(cutoff)
    s = state[state["day"] <= cutoff_ts]
    if s.empty:
        return s.assign(h=pd.Series(dtype=int), target_day=pd.Series(dtype="datetime64[ns]"), y_units=0.0)
    days = np.sort(s["day"].unique())
    ordinal = pd.Series(np.arange(len(days)), index=pd.DatetimeIndex(days))
    last = len(days) - 1
    o = s["day"].map(ordinal)
    origins = s[(s["history"] >= cfg.min_history) & ((last - o) % cfg.origin_step == 0) & (s["day"] < cutoff_ts)]
    if origins.empty:
        return origins.assign(h=pd.Series(dtype=int), target_day=pd.Series(dtype="datetime64[ns]"), y_units=0.0)
    t = training_targets(origins, cfg.horizon)
    t = t[t["target_day"] <= cutoff_ts]
    actual = s[["product_id", "day", "units"]].rename(columns={"day": "target_day", "units": "y_units"})
    # Inner join: only days the shop actually traded (closed days are not targets).
    return t.merge(actual, on=["product_id", "target_day"], how="inner")


def train_lightgbm(rows: pd.DataFrame, objective: str, cfg: ForecastConfig) -> lgb.Booster | None:
    if rows.empty:
        return None
    X = model_matrix(rows)
    y = rows["y_units"].to_numpy() / rows["scale"].to_numpy()
    params = {**cfg.lgbm, "objective": objective}
    if objective == "tweedie":
        params["tweedie_variance_power"] = 1.2
    data = lgb.Dataset(X, y, weight=rows["scale"].to_numpy(), categorical_feature=CATEGORICAL, free_raw_data=True)
    return lgb.train(params, data, num_boost_round=cfg.num_boost_round)


def lightgbm_predict(booster: lgb.Booster, t: pd.DataFrame) -> np.ndarray:
    if t.empty:
        return np.zeros(0)
    pred = booster.predict(model_matrix(t)[FEATURES]) * t["scale"].to_numpy()
    return np.clip(pred, 0.0, None)


# ---------- forecasting at an origin ----------


def target_days(products, start_day, horizon: int) -> pd.DataFrame:
    """Calendar days start+1 .. start+horizon for every product."""
    start = to_day(start_day)
    days = pd.date_range(start + pd.Timedelta(days=1), periods=horizon, freq="D")
    pids = list(products)
    return pd.DataFrame(
        {"product_id": np.repeat(pids, len(days)), "target_day": np.tile(days, len(pids))}
    )


def candidate_forecasts(
    state: pd.DataFrame, forecast_day, targets: pd.DataFrame, boosters: dict[str, lgb.Booster | None]
) -> pd.DataFrame:
    """Every model's forecast for `targets`, made at `forecast_day` from rows up to it."""
    origin = last_rows(state, forecast_day)
    if origin.empty or targets.empty:
        return pd.DataFrame()
    t = expand(origin, targets)
    t["lead"] = (t["target_day"] - to_day(forecast_day)).dt.days
    preds = baseline_predictions(t, state[state["day"] <= to_day(forecast_day)])
    for col in BASELINES:
        t[col] = preds[col].to_numpy()
    for name, booster in boosters.items():
        t[name] = lightgbm_predict(booster, t) if booster is not None else np.nan
    return t


# ---------- the bundle ----------


@dataclass
class ForecastBundle:
    """Everything needed to forecast as of a cutoff; saved with joblib."""

    cutoff: date
    config: dict
    objective: str | None
    booster: str | None  # LightGBM model as text
    group_of: dict[int, str]
    model_for_group: dict[str, str]
    quantiles: dict[str, list[float]]  # "group|bucket" -> [q_low, q_high] in scale units
    error_std: dict[int, float]  # product -> daily forecast error std (units/day)
    product_stats: list[dict]
    metrics: dict
    _booster_obj: lgb.Booster | None = field(default=None, repr=False, compare=False)

    def lightgbm(self) -> lgb.Booster | None:
        if self.booster is None:
            return None
        if self._booster_obj is None:
            self._booster_obj = lgb.Booster(model_str=self.booster)
        return self._booster_obj

    def __getstate__(self):
        d = dict(self.__dict__)
        d["_booster_obj"] = None
        return d


DEFAULT_ERROR_CORRELATION = 0.3
MIN_CORRELATION_WEEKS = 30


def error_correlation(val: pd.DataFrame) -> dict[str, float]:
    """How strongly a product's daily forecast errors move together, per group.

    Daily errors come in streaks (a product has a good or a bad week), so the error
    of a weekly total is larger than independent days would give. With n days of
    scaled errors of variance s2 and average pairwise correlation rho, the weekly
    total has variance n*s2*(1 + (n-1)*rho); solving on the validation weeks gives
    rho. Raw errors (not demeaned) are used, so a persistent bias counts as
    correlation, as it does for a real total. Used by Phase 5's demand sampler.
    """
    v = val[val["lead"] <= 7 * WEEKS_AHEAD]
    if v.empty or "resid_scaled" not in v:
        return {}
    v = v.assign(week=(v["lead"] - 1) // 7, r2=v["resid_scaled"] ** 2)
    weeks = v.groupby(["group", "fold", "product_id", "week"]).agg(
        n=("resid_scaled", "size"), s=("resid_scaled", "sum"), r2=("r2", "sum")
    ).reset_index()
    weeks = weeks[weeks["n"] >= 4]

    def rho(w: pd.DataFrame) -> float | None:
        if len(w) < MIN_CORRELATION_WEEKS or w["r2"].sum() <= 0:
            return None
        n = w["n"].mean()
        s2 = w["r2"].sum() / w["n"].sum()
        ratio = (w["s"] ** 2).mean() / (n * s2)
        return float(np.clip((ratio - 1) / (n - 1), 0.0, 0.95))

    out = {g: round(r, 4) for g, w in weeks.groupby("group") if (r := rho(w)) is not None}
    if (r := rho(weeks)) is not None:
        out["all"] = round(r, 4)
    return out


def _band(res: pd.Series, cfg: ForecastConfig) -> list[float] | None:
    if len(res) < cfg.min_residuals:
        return None
    lo, hi = np.quantile(res.to_numpy(), cfg.quantiles)
    return [float(min(lo, 0.0)), float(max(hi, 0.0))]


def fit(
    state: pd.DataFrame, cutoff, cfg: ForecastConfig | None = None, progress: ProgressFn | None = None,
    always_train_final: bool = False,
) -> ForecastBundle:
    """Train as of `cutoff` from panel rows on or before it (see module docstring).

    always_train_final: train the final LightGBM model even if no group selected it
    (the offline evaluation uses this to score LightGBM against the baselines).
    """
    cfg = cfg or ForecastConfig()
    say = progress or (lambda _msg: None)
    started = time.perf_counter()
    cutoff_ts = to_day(cutoff)
    st = state[state["day"] <= cutoff_ts].copy()
    if st.empty:
        raise ValueError("No demand history on or before the cutoff.")

    now_rows = last_rows(st, cutoff_ts)
    group_now = dict(zip(now_rows["product_id"], classify(now_rows, cfg)))
    scale_now = dict(zip(now_rows["product_id"], now_rows["scale"]))

    # ---- inner validation, entirely within the cutoff ----
    val_parts = []
    trainings = 0
    for k in range(1, cfg.inner_folds + 1):
        origin_day = cutoff_ts - pd.Timedelta(days=k * cfg.inner_gap)
        say(f"Validation fold {k} of {cfg.inner_folds} (origin {origin_day.date().isoformat()})")
        origins = last_rows(st, origin_day)
        origins = origins[origins["history"] >= cfg.min_val_history]
        if origins.empty:
            continue
        actual = st[(st["day"] > origin_day) & (st["day"] <= min(origin_day + pd.Timedelta(days=cfg.horizon), cutoff_ts))]
        targets = actual[["product_id", "day"]].rename(columns={"day": "target_day"})
        targets = targets[targets["product_id"].isin(origins["product_id"])]
        if targets.empty:
            continue
        train = training_rows(st, origin_day, cfg)
        boosters = {}
        for obj in cfg.objectives:
            boosters[f"lightgbm:{obj}"] = train_lightgbm(train, obj, cfg)
            trainings += boosters[f"lightgbm:{obj}"] is not None
        t = candidate_forecasts(st[st["day"] <= origin_day], origin_day, targets, boosters)
        t = t.merge(
            actual[["product_id", "day", "units"]].rename(columns={"day": "target_day", "units": "y_units"}),
            on=["product_id", "target_day"],
        )
        t["fold"] = k
        val_parts.append(t)
    val = pd.concat(val_parts, ignore_index=True) if val_parts else pd.DataFrame()

    # ---- choose LightGBM's loss, then a model per group ----
    objective = None
    scores: dict[str, float] = {}
    if not val.empty:
        for obj in cfg.objectives:
            col = f"lightgbm:{obj}"
            if col in val and val[col].notna().any():
                rows = val[val[col].notna()]
                scores[obj] = weekly_wape(rows, col) or math.inf
        if scores:
            objective = min(scores, key=scores.get)
            val["lightgbm"] = val[f"lightgbm:{objective}"]
    if not val.empty and "lightgbm" not in val:
        val["lightgbm"] = np.nan
    if not val.empty:
        val["group"] = val["product_id"].map(group_now).fillna("new")
        val["bucket"] = bucket_of(val["lead"])

    model_for_group: dict[str, str] = {}
    group_metrics: dict[str, dict] = {}
    for g in GROUPS:
        rows = val[val["group"] == g] if not val.empty else pd.DataFrame()
        per_model = {}
        for m in MODELS:
            if not rows.empty and m in rows and rows[m].notna().all() and len(rows):
                per_model[m] = {**metrics_from_sums(error_sums(rows["y_units"], rows[m])),
                                "weekly_wape": weekly_wape(rows, m)}
        candidates = {m: v["weekly_wape"] for m, v in per_model.items() if v["weekly_wape"] is not None}
        if g == "new" or not candidates:
            choice, reason = "moving_average", (
                "new products (short history) use the moving average"
                if g == "new"
                else "not enough validation data: moving average"
            )
        else:
            choice = min(candidates, key=candidates.get)
            best_baseline = min((m for m in candidates if m != "lightgbm"), key=candidates.get, default=None)
            if choice == "lightgbm":
                reason = f"LightGBM beat the best baseline ({best_baseline}) on validation weekly WAPE"
            elif "lightgbm" in candidates:
                reason = f"{choice} beat LightGBM on validation weekly WAPE, so this group uses the baseline"
            else:
                reason = f"{choice} had the lowest validation weekly WAPE (LightGBM not available)"
        model_for_group[g] = choice
        group_metrics[g] = {
            "products": int(sum(1 for v in group_now.values() if v == g)),
            "selected": choice,
            "reason": reason,
            "validation": per_model,
        }

    # ---- uncertainty and per-product error spread ----
    quantiles: dict[str, list[float]] = {}
    error_std: dict[int, float] = {}
    product_stats: list[dict] = []
    if not val.empty:
        val["selected_pred"] = [row[model_for_group[gr]] for gr, row in zip(val["group"], val.to_dict("records"))]
        val["resid_scaled"] = (val["y_units"] - val["selected_pred"]) / val["scale"]
        pooled = _band(val["resid_scaled"], cfg)
        for g in GROUPS:
            gv = val[val["group"] == g]
            g_band = _band(gv["resid_scaled"], cfg) or pooled
            for name, _, _ in BUCKETS:
                band = _band(gv.loc[gv["bucket"] == name, "resid_scaled"], cfg) or g_band
                quantiles[f"{g}|{name}"] = band or list(cfg.default_band)
        lo_q, hi_q = cfg.quantiles
        inside = []
        for (g, b), part in val.groupby(["group", "bucket"]):
            lo, hi = quantiles.get(f"{g}|{b}", list(cfg.default_band))
            p10 = np.clip(part["selected_pred"] + lo * part["scale"], 0, None)
            p90 = part["selected_pred"] + hi * part["scale"]
            inside.append(((part["y_units"] >= p10) & (part["y_units"] <= p90)).astype(float))
        coverage = float(pd.concat(inside).mean()) if inside else None
        for pid, part in val.groupby("product_id"):
            err = part["y_units"] - part["selected_pred"]
            if len(err) >= 10:
                error_std[int(pid)] = float(err.std(ddof=1))
            sums = error_sums(part["y_units"], part["selected_pred"])
            product_stats.append({"product_id": int(pid), **metrics_from_sums(sums)})
    else:
        coverage = None
    for g in GROUPS:
        for name, _, _ in BUCKETS:
            quantiles.setdefault(f"{g}|{name}", list(cfg.default_band))
    # Products without enough validation rows: the group's median spread, rescaled.
    rel = {}
    for pid, sd in error_std.items():
        rel.setdefault(group_now.get(pid, "new"), []).append(sd / max(scale_now.get(pid, 1.0), 1e-9))
    for pid, g in group_now.items():
        if pid not in error_std:
            ratio = float(np.median(rel[g])) if rel.get(g) else 1.0
            error_std[int(pid)] = ratio * float(scale_now[pid])

    # ---- final model on everything up to the cutoff ----
    booster_str = None
    train_rows_n = 0
    if objective and ("lightgbm" in model_for_group.values() or always_train_final):
        say("Training the final LightGBM model")
        rows = training_rows(st, cutoff_ts, cfg)
        train_rows_n = len(rows)
        booster = train_lightgbm(rows, objective, cfg)
        trainings += booster is not None
        booster_str = booster.model_to_string() if booster is not None else None

    stats_by_pid = {s["product_id"]: s for s in product_stats}
    stats = [
        {
            "product_id": int(pid),
            "product_group": g,
            "model_name": model_for_group[g],
            "daily_error_std": round(error_std[int(pid)], 4),
            "wape": stats_by_pid.get(pid, {}).get("wape"),
            "mae": stats_by_pid.get(pid, {}).get("mae"),
            "bias": stats_by_pid.get(pid, {}).get("bias"),
            "n_obs": stats_by_pid.get(pid, {}).get("n", 0),
        }
        for pid, g in group_now.items()
    ]
    overall = {}
    if not val.empty:
        for m in MODELS + ("selected_pred",):
            if m in val and val[m].notna().all():
                overall["stockwise" if m == "selected_pred" else m] = {
                    **metrics_from_sums(error_sums(val["y_units"], val[m])),
                    "weekly_wape": weekly_wape(val, m),
                }
    metrics = {
        "cutoff": cutoff_ts.date().isoformat(),
        "objective": objective,
        "objective_weekly_wape": {k: (None if v == math.inf else round(v, 4)) for k, v in scores.items()} if not val.empty else {},
        "selection_metric": "weekly_wape",
        "groups": group_metrics,
        "overall_validation": overall,
        "validation_coverage_p10_p90": round(coverage, 4) if coverage is not None else None,
        "error_correlation": error_correlation(val) if not val.empty else {},
        "validation_rows": int(len(val)),
        "inner_folds": cfg.inner_folds,
        "training_rows": int(train_rows_n),
        "lightgbm_trainings": int(trainings),
        "seconds": round(time.perf_counter() - started, 1),
        "quantiles": quantiles,
    }
    return ForecastBundle(
        cutoff=cutoff_ts.date(),
        config=cfg.as_dict(),
        objective=objective,
        booster=booster_str,
        group_of={int(k): v for k, v in group_now.items()},
        model_for_group=model_for_group,
        quantiles=quantiles,
        error_std=error_std,
        product_stats=stats,
        metrics=metrics,
    )


def predict(
    bundle: ForecastBundle, state: pd.DataFrame, forecast_day, horizon: int | None = None,
    cfg: ForecastConfig | None = None,
) -> pd.DataFrame:
    """Forecast the `horizon` days after `forecast_day` from rows on or before it.

    Returns one row per product and target day: product_id, target_day, lead,
    group, model_name, p10, p50, p90, is_closed, plus the origin features (for
    explanations). Closed days are 0; p10 <= p50 <= p90 and all are >= 0.
    """
    cfg = cfg or ForecastConfig()
    horizon = horizon or cfg.horizon
    day = to_day(forecast_day)
    st = state[state["day"] <= day]
    origin = last_rows(st, day)
    if origin.empty:
        return pd.DataFrame()
    targets = target_days(origin["product_id"], day, horizon)
    booster = bundle.lightgbm()
    t = candidate_forecasts(st, day, targets, {"lightgbm": booster} if booster is not None else {})
    if "lightgbm" not in t:
        t["lightgbm"] = np.nan
    fallback_groups = dict(zip(origin["product_id"], classify(origin, cfg)))
    t["group"] = t["product_id"].map(lambda p: bundle.group_of.get(int(p), fallback_groups.get(p, "new")))
    t["model_name"] = t["group"].map(bundle.model_for_group).fillna("moving_average")
    # A group set to LightGBM falls back to the moving average if no model is available.
    t.loc[(t["model_name"] == "lightgbm") & t["lightgbm"].isna(), "model_name"] = "moving_average"
    p50 = np.choose(
        t["model_name"].map({m: i for i, m in enumerate(MODELS)}).to_numpy(),
        [t[m].fillna(0.0).to_numpy() for m in MODELS],
    )
    cal = calendar_frame(t["target_day"].unique())[["target_day", "is_closed"]]
    t = t.merge(cal, on="target_day", how="left")
    t["bucket"] = bucket_of(t["lead"])
    lo = np.array([bundle.quantiles.get(f"{g}|{b}", cfg.default_band)[0] for g, b in zip(t["group"], t["bucket"])])
    hi = np.array([bundle.quantiles.get(f"{g}|{b}", cfg.default_band)[1] for g, b in zip(t["group"], t["bucket"])])
    p50 = np.clip(p50, 0.0, None)
    p10 = np.clip(p50 + lo * t["scale"].to_numpy(), 0.0, None)
    p90 = np.clip(p50 + hi * t["scale"].to_numpy(), 0.0, None)
    p10, p90 = np.minimum(p10, p50), np.maximum(p90, p50)
    closed = t["is_closed"].to_numpy(dtype=bool)
    t["p50"] = np.where(closed, 0.0, p50)
    t["p10"] = np.where(closed, 0.0, p10)
    t["p90"] = np.where(closed, 0.0, p90)
    return t.sort_values(["product_id", "target_day"], ignore_index=True)


def lead_days(forecast_day: date, target_day: date) -> int:
    return (target_day - forecast_day).days


def horizon_end(forecast_day: date, horizon: int) -> date:
    return forecast_day + timedelta(days=horizon)
