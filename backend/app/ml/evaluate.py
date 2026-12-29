"""Offline evaluation of the forecasting pipeline: python -m app.ml.evaluate

Rolling-origin evaluation with an expanding window over the whole dataset:

  for each origin O:
      fit(state, O)      the full pipeline as the app runs it, using data up to O only
                         (its own inner validation picks LightGBM's loss and each
                         group's model, all before O)
      predict the 30 days after O, score them against actual demand

Origins are split chronologically and never shuffled:
  VALIDATION  8 origins every 28 days, Sep 2010 - Mar 2011: where the method was
              studied and its fixed settings judged.
  TEST        5 origins every 28 days, Jul - Nov 2011, the last ending on the last
              data day: scored once, never used to choose or tune anything.

Scores are kept as additive sums (see forecast.error_sums) per fold, group, model
and horizon window, so the app can combine any subset of folds exactly (it shows
only folds that ended on or before simulated today).

Caveat recorded in the report: the 100 forecast products were chosen by sales
before 2011-01-01, so validation folds in 2010 are scored on products picked with
knowledge of how they sold up to the end of 2010. Test folds (2011) are clean.
"""

import argparse
import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from app.ml import forecast as fc
from app.ml.forecast import BUCKETS, GROUPS, ForecastConfig, add_sums, error_sums, metrics_from_sums

logger = logging.getLogger("stockwise.evaluate")

FOLD_STEP_DAYS = 28
VALIDATION_ORIGINS = [date(2010, 9, 8) + timedelta(days=FOLD_STEP_DAYS * k) for k in range(8)]
TEST_ORIGINS = [date(2011, 11, 9) - timedelta(days=FOLD_STEP_DAYS * k) for k in range(4, -1, -1)]
EVAL_MODELS = ("moving_average", "seasonal_naive", "sba", "lightgbm", "stockwise")
TOTAL_HORIZONS = (7, 14, 30)
REPORT_VERSION = 1


# ---------- scoring one fold (pure) ----------


def score_fold(pred: pd.DataFrame, actual: pd.DataFrame, horizon: int) -> dict:
    """Additive error sums for one origin.

    pred: forecast.predict() output (one row per product and target day, with every
          model's column and p10/p50/p90).
    actual: product_id, target_day, y_units on the days the shop actually traded.
    """
    r = pred.merge(actual, on=["product_id", "target_day"], how="inner")
    r = r[r["lead"] <= horizon].copy()
    r["stockwise"] = r["p50"]
    for m in EVAL_MODELS:
        if m not in r:
            r[m] = float("nan")
        r[m] = r[m].where(~r["is_closed"].astype(bool), 0.0)  # every model predicts 0 on planned closed days
    r["fold"] = 0
    daily, totals, weekly, coverage = {}, {}, {}, {}
    for g, part in r.groupby("group"):
        daily[g], totals[g], weekly[g] = {}, {}, {}
        for m in EVAL_MODELS:
            if part[m].isna().any():
                continue
            weekly[g][m] = fc.weekly_sums(part, m)
            daily[g][m] = {b: error_sums(part.loc[part["bucket"] == b, "y_units"], part.loc[part["bucket"] == b, m])
                           for b, _, _ in BUCKETS}
            totals[g][m] = {}
            for h in TOTAL_HORIZONS:
                agg = part[part["lead"] <= h].groupby("product_id")[["y_units", m]].sum()
                totals[g][m][str(h)] = error_sums(agg["y_units"], agg[m])
        inside = (part["y_units"] >= part["p10"]) & (part["y_units"] <= part["p90"])
        coverage[g] = {"inside": int(inside.sum()), "n": int(len(part))}
    series = (
        r.groupby("target_day")[["y_units", "p10", "p50", "p90", "moving_average"]].sum().reset_index()
    )
    return {
        "daily": daily,
        "totals": totals,
        "weekly": weekly,
        "coverage": coverage,
        "series": [
            {"day": d.date().isoformat(), "actual": round(a, 1), "p10": round(lo, 1), "p50": round(p, 1),
             "p90": round(hi, 1), "moving_average": round(ma, 1)}
            for d, a, lo, p, hi, ma in series.itertuples(index=False)
        ],
    }


# ---------- combining folds (pure; also used by the API) ----------


def aggregate(folds: list[dict]) -> dict:
    """Metrics over a set of folds: per group (and "all") and model."""
    groups = sorted({g for f in folds for g in f["daily"]}, key=lambda g: GROUPS.index(g) if g in GROUPS else 99)
    out = {}
    for g in groups + ["all"]:
        gs = groups if g == "all" else [g]
        models = {}
        for m in EVAL_MODELS:
            per_bucket = {b: [] for b, _, _ in BUCKETS}
            per_total = {str(h): [] for h in TOTAL_HORIZONS}
            per_week = []
            present = False
            for f in folds:
                for gg in gs:
                    d = f["daily"].get(gg, {}).get(m)
                    if d is None:
                        continue
                    present = True
                    for b in per_bucket:
                        per_bucket[b].append(d[b])
                    for h in per_total:
                        per_total[h].append(f["totals"][gg][m][h])
                    per_week.append(f["weekly"][gg][m])
            if not present:
                continue
            all_days = add_sums(*[s for v in per_bucket.values() for s in v])
            models[m] = {
                "daily": metrics_from_sums(all_days),
                "weekly": metrics_from_sums(add_sums(*per_week)),
                "by_horizon": {b: metrics_from_sums(add_sums(*v)) for b, v in per_bucket.items()},
                "totals": {h: metrics_from_sums(add_sums(*v)) for h, v in per_total.items()},
            }
        inside = sum(f["coverage"].get(gg, {}).get("inside", 0) for f in folds for gg in gs)
        n = sum(f["coverage"].get(gg, {}).get("n", 0) for f in folds for gg in gs)
        selected = sorted({f["selection"].get(g) for f in folds if f["selection"].get(g)}) if g != "all" else []
        out[g] = {"models": models, "coverage_p10_p90": round(inside / n, 4) if n else None, "selected": selected}
    return out


# ---------- the run ----------


def run_evaluation(state: pd.DataFrame, cfg: ForecastConfig | None = None, origins=None, log=None) -> dict:
    """Evaluate the pipeline on a panel holding the full history. Pure (no DB)."""
    cfg = cfg or ForecastConfig()
    say = log or (lambda m: None)
    started = time.perf_counter()
    plan = origins or ([("validation", o) for o in VALIDATION_ORIGINS] + [("test", o) for o in TEST_ORIGINS])
    data_end = state["day"].max().date()
    folds = []
    for n, (split, origin) in enumerate(plan, 1):
        t0 = time.perf_counter()
        bundle = fc.fit(state, origin, cfg, always_train_final=True)
        pred = fc.predict(bundle, state, origin, cfg.horizon, cfg)
        o = pd.Timestamp(origin)
        end = o + pd.Timedelta(days=cfg.horizon)
        actual = state[(state["day"] > o) & (state["day"] <= end)][["product_id", "day", "units"]].rename(
            columns={"day": "target_day", "units": "y_units"}
        )
        scored = score_fold(pred, actual, cfg.horizon)
        later = state.loc[(state["day"] > o) & (state["day"] <= end), "product_id"].unique()
        folds.append(
            {
                "name": f"{split}-{sum(1 for s, _ in plan[:n] if s == split)}",
                "split": split,
                "origin": origin.isoformat(),
                "test_end": min(end.date(), data_end).isoformat(),
                "objective": bundle.objective,
                "selection": bundle.model_for_group,
                "groups": {g: sum(1 for v in bundle.group_of.values() if v == g) for g in GROUPS},
                "products_forecast": int(pred["product_id"].nunique()),
                "products_without_history": int(len(set(later) - set(pred["product_id"]))),
                "seconds": round(time.perf_counter() - t0, 1),
                **scored,
            }
        )
        say(f"{folds[-1]['name']} origin {origin} done in {folds[-1]['seconds']} s "
            f"(objective {bundle.objective}, selection {bundle.model_for_group})")
    return {
        "version": REPORT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_end": data_end.isoformat(),
        "config": cfg.as_dict(),
        "horizon": cfg.horizon,
        "folds": folds,
        "summary": {
            split: aggregate([f for f in folds if f["split"] == split]) for split in ("validation", "test")
        },
        "seconds": round(time.perf_counter() - started, 1),
        "notes": [
            "Target: daily customer demand from historical_sales (not the stock-capped sales table).",
            "WAPE = sum |error| / sum actual; bias = sum (forecast - actual) / sum actual (positive = over-forecast).",
            "Weekly WAPE (the selection metric) sums each product's forecast and actual over each week ahead "
            "(days 1-7, 8-14, 15-21, 22-28) first; daily WAPE scores single days.",
            "Closed days are predicted 0 by every model and are excluded from the scores.",
            "Model choice per group is made inside each fold, from data before its origin; test folds never influence it.",
            "The 100 forecast products were chosen from sales before 2011-01-01, so 2010 validation folds carry some "
            "selection bias; 2011 test folds do not.",
        ],
    }


def print_summary(report: dict) -> None:
    for split in ("validation", "test"):
        print(f"\n=== {split.upper()} ({sum(1 for f in report['folds'] if f['split'] == split)} folds) ===")
        print(f"{'group':<13}{'model':<16}{'weekly':>8}{'daily':>7}{'MAE':>8}{'bias':>8}{'7d tot':>8}{'30d tot':>8}")
        for g, v in report["summary"][split].items():
            for m, mm in v["models"].items():
                d = mm["daily"]
                fmt = lambda x: f"{x:.3f}" if x is not None else "  -"
                print(f"{g:<13}{m:<16}{fmt(mm['weekly']['wape']):>8}{fmt(d['wape']):>7}{d['mae'] or 0:>8.2f}"
                      f"{fmt(d['bias']):>8}{fmt(mm['totals']['7']['wape']):>8}{fmt(mm['totals']['30']['wape']):>8}")
            if v["coverage_p10_p90"] is not None:
                print(f"{'':<13}p10-p90 coverage {v['coverage_p10_p90']:.1%}  selected: {', '.join(v['selected']) or '-'}")


def main() -> None:
    from sqlalchemy import text

    from app.core.config import settings
    from app.core.db import SessionLocal
    from app.ml import forecast_data
    from app.models import ModelRun, ModelRunKind

    parser = argparse.ArgumentParser(description="Rolling-origin evaluation of the forecasting pipeline.")
    parser.add_argument("--out", type=Path, help="Report path (default: artifacts/evaluation/forecast_eval_<time>.json)")
    parser.add_argument("--no-record", action="store_true", help="Don't record the report in model_runs")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    with SessionLocal() as db:
        last = db.execute(text("SELECT max(sold_at) FROM historical_sales")).scalar()
        if last is None:
            raise SystemExit("No dataset loaded. Run python -m app.data.seed first.")
        inputs = forecast_data.load_inputs(db, last.date())
        logger.info("Loaded %d panel rows for %d products up to %s", len(inputs.state), len(inputs.products), last.date())
        report = run_evaluation(inputs.state, log=logger.info)
        report["products"] = int(len(inputs.products))
        out = args.out or (settings.ARTIFACTS_DIR / "evaluation" / f"forecast_eval_{datetime.now():%Y%m%d-%H%M%S}.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=1), encoding="utf-8")
        if not args.no_record:
            db.add(ModelRun(kind=ModelRunKind.EVALUATION, model_type="rolling_origin_evaluation",
                            trained_until=date.fromisoformat(report["data_end"]), params=report["config"],
                            metrics=report, artifact_path=str(out)))
            db.commit()
    print_summary(report)
    print(f"\nReport: {out}  ({report['seconds']} s)")


if __name__ == "__main__":
    main()
