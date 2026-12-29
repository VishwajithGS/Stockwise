"""Demand forecasting in the app: training, generating, and serving forecasts.

Jobs (app/jobs/forecast_jobs.py, both hold the clock lock so "today" can't move):
  forecast.generate  forecasts the 30 days after simulated today for every forecast
                     product and stores the SHAP explanations. It retrains first when
                     there is no model for this timeline or the latest one is
                     RETRAIN_EVERY_DAYS or more simulated days old. Queued
                     automatically after every advance and every new timeline.
  forecast.train     retrains now, then generates.

Everything is cut at simulated today: training and features read demand up to the
end of today only (app/ml/forecast_data.py), forecasts are made "on" today, and the
API never serves a forecast made after today or a model from another timeline (a
new timeline deletes every training run, with its forecasts, through the cascades).
"""

import logging
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import joblib
import pandas as pd
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import BadRequestError, NotFoundError
from app.ml import evaluate, explain
from app.ml import forecast as fc
from app.ml import forecast_data
from app.ml.forecast import ForecastBundle, ForecastConfig
from app.models import (
    Forecast,
    ForecastExplanation,
    JobRun,
    ModelRun,
    ModelRunKind,
    Product,
    ProductForecastStat,
    User,
)
from app.services import clock_service, demand_source, job_service

logger = logging.getLogger("stockwise.forecast")

TRAIN_JOB = "forecast.train"
GENERATE_JOB = "forecast.generate"
RETRAIN_EVERY_DAYS = 7
# Live mode: which products get ML forecasts (chosen again at every retrain).
LIVE_FORECAST_PRODUCTS = 100
LIVE_MIN_HISTORY_DAYS = 90
LIVE_LOOKBACK_DAYS = 365
KEEP_ARTIFACTS = 3
MODEL_TYPE = "global_lightgbm_direct+baselines"
HORIZONS = (7, 14, 30)
HISTORY_DAYS = 90
LEAD_WINDOWS = {"1-7": (1, 7), "8-14": (8, 14), "15-30": (15, 30), "all": (1, 30)}

# The pipeline settings the app trains with (tests replace this with a faster one).
CONFIG = ForecastConfig()

ProgressFn = Callable[[int, int | None, str | None], None]
_bundles: dict[int, ForecastBundle] = {}


# ---------- runs ----------


def has_forecast_products(db: Session) -> bool:
    return bool(db.scalar(select(func.count(Product.id)).where(Product.is_forecast_product, Product.is_active)))


def latest_training_run(db: Session) -> ModelRun | None:
    """The newest model of the current timeline trained on data up to today at most."""
    state = clock_service.get_state(db)
    if state is None:
        return None
    return db.scalar(
        select(ModelRun)
        .where(
            ModelRun.kind == ModelRunKind.TRAINING,
            ModelRun.timeline_id == state.timeline_id,
            ModelRun.trained_until <= clock_service.get_today(db),
        )
        .order_by(ModelRun.trained_until.desc(), ModelRun.id.desc())
        .limit(1)
    )


def needs_training(db: Session) -> bool:
    run = latest_training_run(db)
    return run is None or (clock_service.get_today(db) - run.trained_until).days >= RETRAIN_EVERY_DAYS


def artifacts_dir() -> Path:
    return Path(settings.ARTIFACTS_DIR) / "models"


def clear_cache() -> None:
    """Forget models held in memory (after their runs were deleted)."""
    _bundles.clear()


def load_bundle(run: ModelRun) -> ForecastBundle:
    if run.id not in _bundles:
        if not run.artifact_path or not Path(run.artifact_path).exists():
            raise NotFoundError("The model file for this run is missing. Retrain the forecasting model.",
                                code="model_missing")
        _bundles.clear()  # keep one model in memory
        _bundles[run.id] = joblib.load(run.artifact_path)
    return _bundles[run.id]


def _prune_artifacts(db: Session) -> None:
    """Keep the newest KEEP_ARTIFACTS model files; older runs keep their rows (and
    forecasts) but lose their file, so they can no longer be used to forecast."""
    runs = db.scalars(
        select(ModelRun).where(ModelRun.kind == ModelRunKind.TRAINING, ModelRun.artifact_path.is_not(None))
        .order_by(ModelRun.id.desc())
    ).all()
    for run in runs[KEEP_ARTIFACTS:]:
        try:
            Path(run.artifact_path).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not delete %s", run.artifact_path)
        run.artifact_path = None
    db.commit()


# ---------- the jobs' work ----------


def request_train(db: Session, user: User) -> JobRun:
    if not has_forecast_products(db):
        raise BadRequestError("There are no active forecast products.", code="no_forecast_products")
    return job_service.enqueue(db, TRAIN_JOB, {}, user)


def train(db: Session, job_id: int | None, progress: ProgressFn | None = None,
          inputs: forecast_data.ForecastInputs | None = None) -> tuple[ModelRun, forecast_data.ForecastInputs]:
    """Train on demand up to simulated today and record the run. Commits."""
    report = progress or (lambda *_: None)
    today = clock_service.get_today(db)
    state = clock_service.ensure_state(db)
    inputs = inputs or forecast_data.load_inputs(db, today)
    if inputs.products.empty:
        raise BadRequestError("There are no active forecast products.", code="no_forecast_products")
    steps = {"n": 1}

    def say(msg: str) -> None:
        steps["n"] += 1
        report(steps["n"], 7, msg)

    report(1, 7, f"Training on demand up to {today.isoformat()}")
    bundle = fc.fit(inputs.state, today, CONFIG, progress=say)
    run = ModelRun(
        kind=ModelRunKind.TRAINING,
        model_type=MODEL_TYPE,
        trained_until=today,
        params=CONFIG.as_dict(),
        metrics=bundle.metrics,
        job_id=job_id,
        timeline_id=state.timeline_id,
    )
    db.add(run)
    db.flush()
    folder = artifacts_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"model_run_{run.id}.joblib"
    joblib.dump(bundle, path)
    run.artifact_path = str(path)
    if bundle.product_stats:
        db.execute(insert(ProductForecastStat), [{"model_run_id": run.id, **s} for s in bundle.product_stats])
    db.commit()
    _bundles.clear()
    _bundles[run.id] = bundle
    _prune_artifacts(db)
    return run, inputs


LIVE_SELECTION_SQL = text(
    """
    WITH hist AS (
        SELECT product_id, min(sold_at) AS first_sale,
               coalesce(sum(quantity) FILTER (WHERE sold_at >= :y0), 0) AS units_year
        FROM sales WHERE sold_at < :t1
        GROUP BY product_id
    )
    SELECT h.product_id
    FROM hist h JOIN products p ON p.id = h.product_id
    WHERE p.is_active AND h.first_sale < :history_before AND h.units_year > 0
    ORDER BY h.units_year DESC, h.product_id
    LIMIT :n
    """
)


def select_live_forecast_products(db: Session) -> list[int]:
    """Live mode: flag as forecast products the top LIVE_FORECAST_PRODUCTS active
    products by units over the last year, among those with at least
    LIVE_MIN_HISTORY_DAYS days of recorded history (first sale to today). Every
    other product uses the 28-day moving average. Only data up to today is read.
    Flushes."""
    today = clock_service.get_today(db)
    ids = [r[0] for r in db.execute(LIVE_SELECTION_SQL, {
        "t1": clock_service.visible_until(db),
        "y0": clock_service.day_start(today - timedelta(days=LIVE_LOOKBACK_DAYS - 1)),
        # first sale day <= today - (MIN - 1), so the history spans MIN days or more
        "history_before": clock_service.day_start(today - timedelta(days=LIVE_MIN_HISTORY_DAYS - 2)),
        "n": LIVE_FORECAST_PRODUCTS,
    }).all()]
    db.execute(text("UPDATE products SET is_forecast_product = (id = ANY(:ids))"), {"ids": ids})
    db.flush()
    return ids


def generate(db: Session, job_id: int | None, progress: ProgressFn | None = None, force_train: bool = False) -> dict:
    """Forecast the next 30 days as of today (training first if due). Commits."""
    report = progress or (lambda *_: None)
    if clock_service.is_live(db) and (force_train or needs_training(db)):
        # Live: the forecast products are chosen again before every retrain.
        select_live_forecast_products(db)
        db.commit()
    if not has_forecast_products(db):
        return {"skipped": "There are no active forecast products."}
    today = clock_service.get_today(db)
    inputs = None
    trained = False
    if force_train or needs_training(db):
        _, inputs = train(db, job_id, progress)
        trained = True
    run = latest_training_run(db)
    bundle = load_bundle(run)
    inputs = inputs or forecast_data.load_inputs(db, today)
    report(6, 7, "Forecasting the next 30 days")
    pred = fc.predict(bundle, inputs.state, today, CONFIG.horizon, CONFIG)

    db.execute(delete(Forecast).where(Forecast.forecast_date == today))
    db.execute(delete(ForecastExplanation).where(ForecastExplanation.forecast_date == today))
    if not pred.empty:
        db.execute(
            insert(Forecast),
            [
                {
                    "product_id": int(r.product_id), "model_run_id": run.id, "forecast_date": today,
                    "target_date": r.target_day.date(), "model_name": r.model_name,
                    "p10": float(r.p10), "p50": float(r.p50), "p90": float(r.p90), "is_closed": bool(r.is_closed),
                }
                for r in pred.itertuples(index=False)
            ],
        )

    report(7, 7, "Explaining the forecasts")
    explanations: list[dict] = []
    booster = bundle.lightgbm()
    ml_rows = pred[pred["model_name"] == "lightgbm"]
    if booster is not None and not ml_rows.empty:
        for pid, per_h in explain.explain_lightgbm(booster, ml_rows, bundle.objective).items():
            explanations += [{"product_id": pid, "horizon": h, "model_name": "lightgbm", "explanation": e}
                             for h, e in per_h.items()]
    for pid, part in pred[pred["model_name"] != "lightgbm"].groupby("product_id"):
        group, model = part["group"].iloc[0], part["model_name"].iloc[0]
        reason = bundle.metrics.get("groups", {}).get(group, {}).get("reason")
        for h, e in explain.explain_baseline(model, group, part, reason).items():
            explanations.append({"product_id": int(pid), "horizon": h, "model_name": model, "explanation": e})
    if explanations:
        db.execute(insert(ForecastExplanation),
                   [{"model_run_id": run.id, "forecast_date": today, **e} for e in explanations])
    db.commit()

    open_rows = pred[~pred["is_closed"]] if not pred.empty else pred
    return {
        "forecast_date": today.isoformat(),
        "model_run_id": run.id,
        "trained": trained,
        "trained_until": run.trained_until.isoformat(),
        "products": int(pred["product_id"].nunique()) if not pred.empty else 0,
        "rows": int(len(pred)),
        "p50_next_7_days": round(float(open_rows.loc[open_rows["lead"] <= 7, "p50"].sum()), 1) if not pred.empty else 0,
        "models": pred.groupby("model_name")["product_id"].nunique().to_dict() if not pred.empty else {},
    }


# ---------- reading ----------


def _latest_forecast_date(db: Session) -> date | None:
    """The newest forecast set made on or before today (within this timeline)."""
    return db.scalar(select(func.max(Forecast.forecast_date)).where(Forecast.forecast_date <= clock_service.get_today(db)))


def _run_summary(db: Session, run: ModelRun | None) -> dict | None:
    if run is None:
        return None
    today = clock_service.get_today(db)
    age = (today - run.trained_until).days
    return {
        "id": run.id,
        "trained_until": run.trained_until,
        "objective": run.metrics.get("objective"),
        "age_days": age,
        "retrain_due_in_days": max(RETRAIN_EVERY_DAYS - age, 0),
        "model_type": run.model_type,
    }


def overview(db: Session) -> dict:
    fdate = _latest_forecast_date(db)
    products = forecast_data.forecast_products(db)
    run_id = db.scalar(select(func.max(Forecast.model_run_id)).where(Forecast.forecast_date == fdate)) if fdate else None
    stats = {s.product_id: s for s in db.scalars(select(ProductForecastStat).where(ProductForecastStat.model_run_id == run_id))} if run_id else {}
    totals = {}
    if fdate:
        rows = db.execute(
            text(
                """
                SELECT product_id,
                       SUM(p50) FILTER (WHERE target_date <= :d7) AS next_7,
                       SUM(p50) FILTER (WHERE target_date <= :d30) AS next_30
                FROM forecasts WHERE forecast_date = :fd GROUP BY product_id
                """
            ),
            {"fd": fdate, "d7": fdate + timedelta(days=7), "d30": fdate + timedelta(days=30)},
        ).all()
        totals = {r.product_id: (r.next_7, r.next_30) for r in rows}
    items = []
    for p in products.itertuples(index=False):
        s = stats.get(p.product_id)
        t = totals.get(p.product_id, (None, None))
        items.append({
            "product_id": p.product_id, "sku": p.sku, "name": p.name,
            "category_name": p.category_name, "group": s.product_group if s else None,
            "model_name": s.model_name if s else None,
            "daily_error_std": s.daily_error_std if s else None,
            "next_7_p50": round(t[0], 1) if t[0] is not None else None,
            "next_30_p50": round(t[1], 1) if t[1] is not None else None,
        })
    return {
        "today": clock_service.get_today(db),
        "forecast_date": fdate,
        "model_run": _run_summary(db, db.get(ModelRun, run_id) if run_id else latest_training_run(db)),
        "items": items,
    }


def _check_horizon(horizon: int) -> None:
    if horizon not in HORIZONS:
        raise BadRequestError("Horizon must be 7, 14 or 30 days.", code="invalid_horizon",
                              details={"allowed": list(HORIZONS)})


def _forecast_product(db: Session, product_id: int) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise NotFoundError("Product not found.")
    if not product.is_forecast_product:
        raise NotFoundError("This product is not a forecast product.", code="not_forecast_product")
    return product


DEMAND_HISTORY_SQL = """
    SELECT d::date AS day,
           COALESCE(sd.is_open, true) AS is_open,
           COALESCE(a.units, 0)::float AS units
    FROM generate_series(CAST(:start AS date), CAST(:today AS date), interval '1 day') AS d
    LEFT JOIN store_days sd ON sd.day = d::date
    LEFT JOIN (
        SELECT (sold_at AT TIME ZONE :tz)::date AS day, SUM(quantity) AS units
        FROM {demand} d
        WHERE product_id = :pid AND sold_at >= :t0 AND sold_at < :t1
        GROUP BY 1
    ) a ON a.day = d::date
    ORDER BY 1
"""


def product_forecast(db: Session, product_id: int, horizon: int) -> dict:
    _check_horizon(horizon)
    product = _forecast_product(db, product_id)
    today = clock_service.get_today(db)
    start = today - timedelta(days=HISTORY_DAYS - 1)
    history = [
        {"day": r.day, "is_open": r.is_open, "actual": r.units if r.is_open else None}
        for r in db.execute(
            demand_source.sql(db, DEMAND_HISTORY_SQL),
            demand_source.params(start=start, today=today, pid=product_id,
                                 t0=clock_service.day_start(start), t1=clock_service.visible_until(db)),
        )
    ]
    fdate = _latest_forecast_date(db)
    rows = []
    stat = None
    if fdate:
        rows = list(db.scalars(
            select(Forecast)
            .where(Forecast.product_id == product_id, Forecast.forecast_date == fdate,
                   Forecast.target_date <= fdate + timedelta(days=horizon))
            .order_by(Forecast.target_date)
        ))
        if rows:
            stat = db.get(ProductForecastStat, (rows[0].model_run_id, product_id))
    points = [
        {"day": f.target_date, "p10": round(f.p10, 3), "p50": round(f.p50, 3), "p90": round(f.p90, 3),
         "is_closed": f.is_closed}
        for f in rows
    ]
    return {
        "product": {"id": product.id, "sku": product.sku, "name": product.name},
        "today": today,
        "forecast_date": fdate,
        "horizon": horizon,
        "group": stat.product_group if stat else None,
        "model_name": rows[0].model_name if rows else None,
        "daily_error_std": stat.daily_error_std if stat else None,
        "validation_wape": stat.wape if stat else None,
        "total_p50": round(sum(p["p50"] for p in points), 1),
        "history": history,
        "forecast": points,
        "units": "units per day",
    }


def product_explanation(db: Session, product_id: int, horizon: int) -> dict:
    _check_horizon(horizon)
    _forecast_product(db, product_id)
    fdate = _latest_forecast_date(db)
    row = db.scalar(
        select(ForecastExplanation).where(
            ForecastExplanation.product_id == product_id,
            ForecastExplanation.forecast_date == fdate,
            ForecastExplanation.horizon == horizon,
        )
    ) if fdate else None
    if row is None:
        return {"product_id": product_id, "forecast_date": fdate, "horizon": horizon, "available": False,
                "model_name": None, "explanation": None}
    return {"product_id": product_id, "forecast_date": fdate, "horizon": horizon, "available": True,
            "model_name": row.model_name, "explanation": row.explanation}


def performance(db: Session) -> dict:
    run = latest_training_run(db)
    if run is None:
        return {"model_run": None, "trained_until": None, "groups": {}, "overall_validation": {},
                "validation_coverage_p10_p90": None, "details": {}}
    m = run.metrics
    return {
        "model_run": _run_summary(db, run),
        "trained_until": run.trained_until,
        "groups": m.get("groups", {}),
        "overall_validation": m.get("overall_validation", {}),
        "validation_coverage_p10_p90": m.get("validation_coverage_p10_p90"),
        "details": {k: m.get(k) for k in ("validation_rows", "training_rows", "inner_folds", "lightgbm_trainings", "seconds")},
    }


ACCURACY_SQL = """
WITH f AS (
    SELECT DISTINCT ON (f.product_id, f.target_date)
           f.product_id, f.target_date, f.forecast_date, f.model_name, f.p10, f.p50, f.p90, f.model_run_id
    FROM forecasts f
    WHERE f.target_date <= :today AND NOT f.is_closed
      AND (f.target_date - f.forecast_date) BETWEEN :lo AND :hi
      {product_filter}
    ORDER BY f.product_id, f.target_date, f.forecast_date DESC
), a AS (
    SELECT product_id, (sold_at AT TIME ZONE :tz)::date AS day, SUM(quantity)::float AS units
    FROM {demand} d
    WHERE sold_at < :t1 AND product_id IN (SELECT DISTINCT product_id FROM f)
      AND sold_at >= (SELECT CAST(min(target_date) AS timestamp) AT TIME ZONE :tz FROM f)
    GROUP BY 1, 2
)
SELECT f.product_id, f.target_date, f.model_name, f.p10, f.p50, f.p90,
       COALESCE(a.units, 0) AS actual, s.product_group
FROM f
LEFT JOIN a ON a.product_id = f.product_id AND a.day = f.target_date
LEFT JOIN product_forecast_stats s ON s.model_run_id = f.model_run_id AND s.product_id = f.product_id
LEFT JOIN store_days sd ON sd.day = f.target_date
WHERE COALESCE(sd.is_open, true)
"""


def accuracy(db: Session, *, product_id: int | None, lead: str) -> dict:
    """Stored forecasts against the demand that has since happened (up to today).

    For each product and past day, the freshest forecast made 1-7 (or 8-14, 15-30)
    days before it is compared with actual customer demand on that day.
    """
    if lead not in LEAD_WINDOWS:
        raise BadRequestError(f"lead must be one of {', '.join(LEAD_WINDOWS)}.", code="invalid_lead")
    if product_id is not None:
        _forecast_product(db, product_id)
    lo, hi = LEAD_WINDOWS[lead]
    sql = demand_source.sql(db, ACCURACY_SQL.format(
        product_filter="AND f.product_id = :pid" if product_id else "", demand="{demand}"))
    params = demand_source.params(today=clock_service.get_today(db), lo=lo, hi=hi, t1=clock_service.visible_until(db))
    if product_id:
        params["pid"] = product_id
    df = pd.DataFrame(db.execute(sql, params).mappings().all(),
                      columns=["product_id", "target_date", "model_name", "p10", "p50", "p90", "actual", "product_group"])
    if df.empty:
        return {"lead": lead, "days": 0, "overall": None, "by_group": {}, "by_model": {}, "coverage_p10_p90": None, "series": []}
    by_group = {g: fc.metrics_from_sums(fc.error_sums(p["actual"], p["p50"])) for g, p in df.groupby(df["product_group"].fillna("new"))}
    by_model = {m: fc.metrics_from_sums(fc.error_sums(p["actual"], p["p50"])) for m, p in df.groupby("model_name")}
    series = df.groupby("target_date")[["actual", "p10", "p50", "p90"]].sum().reset_index()
    inside = ((df["actual"] >= df["p10"]) & (df["actual"] <= df["p90"])).mean()
    return {
        "lead": lead,
        "days": int(df["target_date"].nunique()),
        "overall": fc.metrics_from_sums(fc.error_sums(df["actual"], df["p50"])),
        "by_group": by_group,
        "by_model": by_model,
        "coverage_p10_p90": round(float(inside), 4),
        "series": [
            {"day": r.target_date, "actual": round(r.actual, 1), "p10": round(r.p10, 1), "p50": round(r.p50, 1), "p90": round(r.p90, 1)}
            for r in series.itertuples(index=False)
        ],
    }


def evaluation(db: Session) -> dict:
    """The latest offline evaluation, limited to folds whose test window ended by today."""
    run = db.scalar(
        select(ModelRun).where(ModelRun.kind == ModelRunKind.EVALUATION).order_by(ModelRun.id.desc()).limit(1)
    )
    today = clock_service.get_today(db)
    if run is None:
        return {"available": False, "today": today, "folds_total": 0, "folds_visible": 0}
    report = run.metrics
    visible = [f for f in report.get("folds", []) if date.fromisoformat(f["test_end"]) <= today]
    return {
        "available": True,
        "today": today,
        "run_id": run.id,
        "generated_at": report.get("generated_at"),
        "data_end": report.get("data_end"),
        "folds_total": len(report.get("folds", [])),
        "folds_visible": len(visible),
        "summary": {
            split: evaluate.aggregate([f for f in visible if f["split"] == split])
            for split in ("validation", "test")
        },
        "folds": [
            {k: f[k] for k in ("name", "split", "origin", "test_end", "objective", "selection", "groups",
                               "products_forecast", "series")}
            for f in visible
        ],
        "notes": report.get("notes", []),
    }
