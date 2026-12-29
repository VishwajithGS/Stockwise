"""Strategy backtesting in the app (Phase 6).

POST /backtests creates a backtest_runs row and queues a `backtest.run` job. The job:
  1. loads the inputs: the chosen forecast products (cost, price, review period,
     supplier lead time), their demand lines from historical_sales between the
     starting-stock window before the tuning period and the end of the test period,
     and the closed days. Nothing after the test period is read, and the test
     period must end on or before simulated today.
  2. makes sure a walk-forward forecast exists for every review day, from the cache
     (backtest_forecasts) or by training (app/ml/walk_forward.py). Each new forecast
     is committed straight away, so an interrupted run keeps its work.
  3. runs app/simulation/backtest.run_backtest (pure, in memory): tuning on the
     tuning period, then one test run per strategy.
  4. stores the tuned settings, the totals, the summary text and one
     backtest_results row per strategy and product.

Backtests never touch the live timeline (stock, sales, purchase orders), so they don't
take the clock lock; one backtest runs at a time. A run is shown only if its test
period ends on or before simulated today.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import insert, select, text, update
from sqlalchemy.orm import Session

from app.core import business
from app.core.config import settings
from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.ml import forecast_data
from app.ml import walk_forward as wf
from app.models import (
    AppSettings,
    BacktestForecast,
    BacktestResult,
    BacktestRun,
    JobRun,
    JobStatus,
    Product,
    User,
)
from app.schemas.backtest import BacktestCreate
from app.schemas.forecast import DEMAND_NOTE
from app.services import clock_service, demand_source, forecast_service, job_service
from app.simulation import backtest as bt
from app.simulation.engine import DemandLine

logger = logging.getLogger("stockwise.backtest")

BACKTEST_JOB = "backtest.run"
CACHE_VERSION = 1
RETRAIN_CHOICES = (7, 28)
MIN_TUNING_DAYS = 56
MIN_TEST_DAYS = 28
ADVISORY_LOCK = 606_001  # serialises "is a backtest already running?" checks

# Default periods: tuning on 2010 (from the first day with 90 days of history behind
# it to the last trading day before Christmas), testing on 2011 up to the last data day.
DEFAULT_TUNING = (date(2010, 3, 1), date(2010, 12, 23))
DEFAULT_TEST = (date(2011, 1, 4), date(2011, 12, 9))

ASSUMPTIONS = [
    "These are simulated results: every strategy replays the same real customer demand from the dataset, "
    "but the orders, deliveries and stock levels are simulated.",
    "Sales are used as a proxy for demand. When the real shop ran out, the dataset shows no demand, so "
    "true demand (and lost sales) may be higher than shown.",
    "Unit costs, supplier lead times, the holding cost rate and the ordering cost are synthetic assumptions, "
    "so the money figures show the relative cost of each strategy, not real amounts.",
    "Each product is ordered separately and every order costs the same fixed ordering cost; there are no "
    "minimum order quantities or shared delivery costs.",
    "Lost margin counts lost units at (selling price - unit cost); lost customers or goodwill are not counted.",
    "Lead times are drawn at random per order (the same draws for every strategy); the strategies plan with "
    "the supplier's average, rounded up.",
    "Each strategy uses one setting for all products, the one with the lowest total cost on the tuning period.",
]

ProgressFn = Callable[[int, int | None, str | None], None]


# ---------- periods and defaults ----------


def data_range(db: Session) -> tuple[date | None, date | None]:
    row = db.execute(
        demand_source.sql(db, "SELECT (min(sold_at) AT TIME ZONE :tz)::date, (max(sold_at) AT TIME ZONE :tz)::date FROM {demand} d"),
        demand_source.params(),
    ).one()
    return row[0], row[1]


def allowed_range(db: Session) -> tuple[date | None, date | None]:
    """Earliest tuning start and latest test end. Live mode stops at yesterday:
    today is still being recorded."""
    first, last = data_range(db)
    if first is None:
        return None, None
    window = settings.STARTING_STOCK_WINDOW_DAYS
    today = clock_service.get_today(db)
    latest = today - timedelta(days=1) if clock_service.is_live(db) else today
    return first + timedelta(days=window), min(last, latest)


def _default_periods(lo: date, hi: date, dataset: bool = True) -> dict | None:
    """The standard dataset periods when they fit, else the first 60% of the
    available days for tuning and the rest for the test (always in live mode)."""
    t0, t1 = DEFAULT_TUNING
    s0, s1 = DEFAULT_TEST
    if dataset and lo <= t0 and (min(hi, s1) - s0).days + 1 >= MIN_TEST_DAYS:
        return {"tuning_start": t0, "tuning_end": t1, "test_start": s0, "test_end": min(hi, s1)}
    span = (hi - lo).days + 1
    if span < MIN_TUNING_DAYS + MIN_TEST_DAYS:
        return None
    tuning_days = max(MIN_TUNING_DAYS, int(span * 0.6))
    tuning_end = lo + timedelta(days=tuning_days - 1)
    return {"tuning_start": lo, "tuning_end": tuning_end, "test_start": tuning_end + timedelta(days=1), "test_end": hi}


def _settings_row(db: Session) -> AppSettings | None:
    return db.get(AppSettings, 1)


def forecast_product_list(db: Session) -> list[dict]:
    rows = db.execute(
        select(Product.id, Product.sku, Product.name)
        .where(Product.is_forecast_product.is_(True), Product.is_active.is_(True))
        .order_by(Product.name)
    ).all()
    return [{"id": r.id, "sku": r.sku, "name": r.name} for r in rows]


def defaults(db: Session) -> dict:
    lo, hi = allowed_range(db)
    s = _settings_row(db)
    periods = _default_periods(lo, hi, not clock_service.is_live(db)) if lo and hi and lo <= hi else None
    reason = None
    live = clock_service.is_live(db)
    if lo is None:
        reason = "No sales history yet." if live else "No dataset loaded."
    elif periods is None:
        reason = (f"Not enough history up to {'yesterday' if live else 'simulated today'}: a backtest needs "
                  f"{MIN_TUNING_DAYS} tuning days and {MIN_TEST_DAYS} test days after {lo.isoformat()}. "
                  + ("Import or record more sales history first." if live else "Advance the clock first."))
    return {
        "available": periods is not None,
        "reason": reason,
        "today": clock_service.get_today(db),
        "earliest_start": lo,
        "latest_end": hi,
        "periods": periods,
        "min_tuning_days": MIN_TUNING_DAYS,
        "min_test_days": MIN_TEST_DAYS,
        "ordering_cost": s.ordering_cost if s else Decimal("20.00"),
        "ordering_cost_is_synthetic": s.ordering_cost_is_synthetic if s else True,
        "holding_cost_rate": s.holding_cost_rate if s else Decimal("0.20"),
        "holding_cost_is_synthetic": s.holding_cost_is_synthetic if s else True,
        "retrain_choices": list(RETRAIN_CHOICES),
        "default_retrain_every_days": RETRAIN_CHOICES[0],
        "products": forecast_product_list(db),
        "active_job": _active_job(db),
        "currency": business.currency(),
    }


def _invalid(message: str) -> BadRequestError:
    return BadRequestError(message, code="invalid_backtest_period")


def resolve(db: Session, req: BacktestCreate) -> dict:
    """The full configuration of a run: the request with defaults filled in, validated."""
    lo, hi = allowed_range(db)
    live = clock_service.is_live(db)
    if lo is None:
        raise BadRequestError("No sales history yet." if live else "No dataset loaded.", code="no_dataset")
    base = _default_periods(lo, hi, not clock_service.is_live(db)) or {}
    p = {k: getattr(req, k) or base.get(k) for k in ("tuning_start", "tuning_end", "test_start", "test_end")}
    if any(v is None for v in p.values()):
        raise _invalid("Not enough sales history for a backtest yet. Import or record more first." if live else
                       "Not enough history up to simulated today for the default periods. Advance the clock first.")
    if p["tuning_start"] < lo:
        raise _invalid(f"The tuning period can start on {lo.isoformat()} at the earliest "
                       f"(the starting stock needs {settings.STARTING_STOCK_WINDOW_DAYS} days of history).")
    if (p["tuning_end"] - p["tuning_start"]).days + 1 < MIN_TUNING_DAYS:
        raise _invalid(f"The tuning period must be at least {MIN_TUNING_DAYS} days long.")
    if p["test_start"] <= p["tuning_end"]:
        raise _invalid("The test period must start after the tuning period ends.")
    if (p["test_end"] - p["test_start"]).days + 1 < MIN_TEST_DAYS:
        raise _invalid(f"The test period must be at least {MIN_TEST_DAYS} days long.")
    if p["test_end"] > hi:
        raise _invalid(f"The test period must end by {hi.isoformat()}: simulated today, or the last data day. "
                       "A backtest can't use days the clock hasn't reached.")

    available = {r["id"] for r in forecast_product_list(db)}
    ids = sorted(set(req.product_ids)) if req.product_ids else sorted(available)
    unknown = [i for i in ids if i not in available]
    if unknown:
        raise BadRequestError("Backtests run on forecast products only.", code="not_forecast_products",
                              details={"product_ids": unknown})
    if not ids:
        raise BadRequestError("There are no forecast products.", code="no_forecast_products")
    s = _settings_row(db)
    ordering = req.ordering_cost if req.ordering_cost is not None else (s.ordering_cost if s else Decimal("20.00"))
    holding = req.holding_cost_rate if req.holding_cost_rate is not None else (s.holding_cost_rate if s else Decimal("0.20"))
    return {
        **{k: v.isoformat() for k, v in p.items()},
        "product_ids": ids,
        "all_forecast_products": set(ids) == available,
        "ordering_cost": str(Decimal(ordering).quantize(Decimal("0.01"))),
        "holding_cost_rate": str(Decimal(holding)),
        "retrain_every_days": req.retrain_every_days,
        "seed": settings.SYNTHETIC_SEED,
        "starting_stock_days": settings.STARTING_STOCK_DAYS,
        "starting_stock_window_days": settings.STARTING_STOCK_WINDOW_DAYS,
        "fixed_grid": [dict(g) for g in bt.FIXED_GRID],
        "service_levels": list(bt.SERVICE_LEVEL_GRID),
        "ordering_cost_is_synthetic": s.ordering_cost_is_synthetic if s else True,
        "holding_cost_is_synthetic": s.holding_cost_is_synthetic if s else True,
    }


def _active_job(db: Session) -> JobRun | None:
    return db.scalar(
        select(JobRun).where(JobRun.type == BACKTEST_JOB, JobRun.status.in_([JobStatus.PENDING, JobStatus.RUNNING]))
        .order_by(JobRun.id.desc()).limit(1)
    )


def start(db: Session, req: BacktestCreate, user: User) -> tuple[BacktestRun, JobRun]:
    """Validate, create the run and queue its job. 409 while another backtest runs."""
    config = resolve(db, req)
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": ADVISORY_LOCK})
    active = _active_job(db)
    if active is not None:
        db.rollback()
        raise ConflictError("A backtest is already running. Wait for it to finish.", code="backtest_running",
                            details={"active_job": active.id})
    run = BacktestRun(
        created_by=user.id,
        tuning_start=date.fromisoformat(config["tuning_start"]),
        tuning_end=date.fromisoformat(config["tuning_end"]),
        test_start=date.fromisoformat(config["test_start"]),
        test_end=date.fromisoformat(config["test_end"]),
        product_count=len(config["product_ids"]),
        config=config,
        details={},
    )
    db.add(run)
    db.flush()
    run_id = run.id
    job = job_service.enqueue(db, BACKTEST_JOB, {"run_id": run_id}, user)  # commits (and releases the lock)
    db.execute(update(BacktestRun).where(BacktestRun.id == run_id).values(job_id=job.id))
    db.commit()
    return db.get(BacktestRun, run_id), job


# ---------- the job ----------


def _config(run: BacktestRun) -> bt.BacktestConfig:
    c = run.config
    return bt.BacktestConfig(
        tuning=bt.Period(run.tuning_start, run.tuning_end),
        test=bt.Period(run.test_start, run.test_end),
        costs=bt.CostSettings(holding_cost_rate=float(c["holding_cost_rate"]), ordering_cost=float(c["ordering_cost"])),
        seed=int(c["seed"]),
        starting_stock_days=int(c["starting_stock_days"]),
        starting_stock_window_days=int(c["starting_stock_window_days"]),
        fixed_grid=tuple(c["fixed_grid"]),
        service_levels=tuple(c["service_levels"]),
    )


PRODUCT_SPEC_SQL = text(
    """
    SELECT p.id, p.sku, p.name, p.unit_cost, p.unit_price, p.review_period_days,
           s.avg_lead_time_days, s.lead_time_std_days
    FROM products p LEFT JOIN suppliers s ON s.id = p.supplier_id
    WHERE p.id = ANY(:ids) ORDER BY p.id
    """
)

LINES_SQL = """
    SELECT product_id, quantity, unit_price, invoice_no, sold_at
    FROM {demand} d
    WHERE product_id = ANY(:ids) AND sold_at >= :t0 AND sold_at < :t1
    ORDER BY sold_at, id
"""


def load_products(db: Session, ids: list[int]) -> tuple[list[bt.ProductSpec], dict[int, dict]]:
    specs, info = [], {}
    for r in db.execute(PRODUCT_SPEC_SQL, {"ids": ids}).all():
        specs.append(bt.ProductSpec(
            product_id=r.id, unit_cost=float(r.unit_cost or 0), unit_price=float(r.unit_price or 0),
            review_period_days=int(r.review_period_days or 7),
            lead_time_mean=float(r.avg_lead_time_days) if r.avg_lead_time_days is not None else 7.0,
            lead_time_std=float(r.lead_time_std_days) if r.lead_time_std_days is not None else 0.0,
        ))
        info[r.id] = {"sku": r.sku, "name": r.name, "has_supplier": r.avg_lead_time_days is not None}
    return specs, info


def load_history(db: Session, ids: list[int], first_day: date, last_day: date) -> bt.DemandHistory:
    """Demand lines from first_day to last_day (inclusive), never later."""
    rows = db.execute(demand_source.sql(db, LINES_SQL),
                      {"ids": ids, "t0": clock_service.day_start(first_day),
                       "t1": clock_service.day_start(last_day + timedelta(days=1))}).all()
    # In business time, so line.sold_at.date() is the business day (UTC in simulation).
    zone = business.current().zone
    lines = [DemandLine(r.product_id, int(r.quantity), r.unit_price, r.invoice_no, r.sold_at.astimezone(zone))
             for r in rows]
    closed = forecast_data.load_closed_days(db, last_day)
    return bt.DemandHistory(lines, ids, first_day, last_day, closed)


def cache_key(db: Session, every: int) -> str:
    """Identifies forecasts that can be reused: same model settings, retrain interval,
    forecast products and dataset."""
    ids = [r["id"] for r in forecast_product_list(db)]
    fp = db.execute(
        demand_source.sql(db, "SELECT count(*), coalesce(sum(quantity), 0), max(sold_at) FROM {demand} d WHERE product_id = ANY(:ids)"),
        {"ids": ids},
    ).one()
    closed = db.scalar(text("SELECT count(*) FROM store_days WHERE NOT is_open"))
    key = {
        "v": CACHE_VERSION, "every": every, "cfg": forecast_service.CONFIG.as_dict(), "ids": sorted(ids),
        "data": [int(fp[0]), int(fp[1]), fp[2].isoformat() if fp[2] else None, int(closed or 0)],
    }
    if clock_service.is_live(db):
        # Live forecasts never share a cache with the dataset's (and the simulation
        # key stays exactly as before, so its cache remains valid).
        ctx = business.current()
        key["live"] = {"tz": ctx.tz_name, "closed_weekdays": sorted(ctx.rules.closed_weekdays),
                       "holidays": ctx.rules.holiday_country}
    blob = json.dumps(key, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:64]


def ensure_forecasts(db: Session, days: list[date], every: int, last_day: date,
                     progress: Callable[[str], None]) -> tuple[dict[date, bt.ForecastSet], dict]:
    """Walk-forward forecasts for `days`, from the cache or trained now (and cached)."""
    key = cache_key(db, every)
    rows = db.scalars(select(BacktestForecast).where(BacktestForecast.cache_key == key,
                                                     BacktestForecast.forecast_day.in_(days)))
    sets = {r.forecast_day: wf.from_payload(r.forecast_day, r.model_cutoff, r.payload) for r in rows}
    missing = [d for d in sorted(days) if d not in sets]
    stats = {"cache_key": key, "forecast_days": len(days), "cached": len(days) - len(missing), "computed": len(missing), "fits": 0}
    if missing:
        if max(missing) > last_day:
            raise bt.FutureDataError("A forecast day after the end of the backtest.")
        inputs = forecast_data.load_inputs(db, last_day)
        walker = wf.WalkForward(inputs.state, every, forecast_service.CONFIG)
        for n, d in enumerate(missing, 1):
            fs = walker.forecast(d)
            db.execute(insert(BacktestForecast).values(cache_key=key, forecast_day=d, model_cutoff=fs.model_cutoff,
                                                      payload=wf.to_payload(fs)))
            db.commit()
            sets[d] = wf.from_payload(d, fs.model_cutoff, wf.to_payload(fs))
            progress(f"Forecast {n} of {len(missing)} ({d.isoformat()}, model trained to {fs.model_cutoff.isoformat()})")
        stats["fits"] = walker.fits
    return sets, stats


def provider_for(sets: dict[date, bt.ForecastSet]) -> bt.ForecastProvider:
    days = sorted(sets)

    def provide(today: date) -> bt.ForecastSet | None:
        i = bisect.bisect_right(days, today)
        return sets[days[i - 1]] if i else None

    return provide


def execute(db: Session, config: bt.BacktestConfig, ids: list[int], every: int, report: ProgressFn) -> dict:
    """Load the inputs, make sure every review day has a forecast, run the backtest.
    Reads nothing after config.test.end."""
    products, info = load_products(db, ids)
    window = config.starting_stock_window_days
    history = load_history(db, ids, config.tuning.start - timedelta(days=window), config.test.end)
    review = sorted(set(bt.review_days(products, config.tuning)) | set(bt.review_days(products, config.test)))
    key = cache_key(db, every)
    cached = set(db.scalars(select(BacktestForecast.forecast_day).where(
        BacktestForecast.cache_key == key, BacktestForecast.forecast_day.in_(review))))
    total = (len(review) - len(cached)) + bt.steps(config)
    done = 0

    def step(message: str) -> None:
        nonlocal done
        done += 1
        report(min(done, total), total, message)

    report(0, total, "Loading forecasts")
    sets, fstats = ensure_forecasts(db, review, every, config.test.end, step)
    outcome = bt.run_backtest(products, history, config, provider_for(sets), progress=step)
    return {"outcome": outcome, "products": products, "info": info, "forecasts": fstats, "total": total}


def _money(x: float) -> Decimal:
    return Decimal(str(round(float(x), 2))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _clean(totals: dict) -> dict:
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in totals.items()}


def run(db: Session, job_id: int, run_id: int, progress: ProgressFn | None = None) -> dict:
    started = time.perf_counter()
    report = progress or (lambda *_a: None)
    run_row = db.get(BacktestRun, run_id)
    if run_row is None:
        raise NotFoundError("Backtest run not found.", code="backtest_not_found")
    run_row.job_id = job_id
    db.commit()
    today = clock_service.get_today(db)
    if run_row.test_end > today:
        raise BadRequestError("The test period now ends after simulated today (the clock was reset). "
                              "Start a new backtest.", code="invalid_backtest_period")
    config = _config(run_row)
    ex = execute(db, config, list(run_row.config["product_ids"]), int(run_row.config["retrain_every_days"]), report)
    outcome, products, info, fstats = ex["outcome"], ex["products"], ex["info"], ex["forecasts"]
    names = {pid: f"{v['name']} ({v['sku']})" for pid, v in info.items()}
    rows = bt.product_rows(outcome.test)
    test_totals = {n: outcome.test[n].totals for n in bt.STRATEGIES}
    run_row.tuning = {
        n: {
            "chosen": t["chosen"],
            "at_grid_edge": t["at_grid_edge"],
            "totals": _clean(t["totals"]),
            "grid": [{"params": g["params"], "totals": _clean(g["totals"]), "notes": g["notes"]} for g in t["grid"]],
        }
        for n, t in outcome.tuning.items()
    }
    run_row.summary = {
        n: {"params": outcome.test[n].params, "totals": _clean(test_totals[n]), "notes": outcome.test[n].notes}
        for n in bt.STRATEGIES
    }
    run_row.summary_text = bt.summary_text(test_totals, config.tuning, config.test, len(products), rows, names,
                                         currency=business.currency())
    run_row.details = {
        "forecasts": fstats,
        "seconds": round(time.perf_counter() - started, 1),
        "products_without_supplier": [pid for pid, v in info.items() if not v["has_supplier"]],
        "ml_better_products": sum(1 for r in rows if r["ml_saving_vs_ma"] > 0.5),
        "ml_worse_products": sum(1 for r in rows if r["ml_saving_vs_ma"] < -0.5),
    }
    run_row.finished_at = datetime.now(timezone.utc)
    db.execute(insert(BacktestResult), [
        {
            "run_id": run_id, "strategy": n, "product_id": pid,
            "starting_stock": r.starting_stock, "units_demanded": r.units_demanded, "units_sold": r.units_sold,
            "units_lost": r.units_lost, "fill_rate": r.fill_rate, "stockout_days": r.stockout_days,
            "revenue": _money(r.revenue), "lost_revenue": _money(r.lost_revenue), "lost_margin": _money(r.lost_margin),
            "avg_inventory_units": round(r.avg_inventory_units, 3), "avg_inventory_value": _money(r.avg_inventory_value),
            "holding_cost": _money(r.holding_cost), "orders": r.orders, "units_ordered": r.units_ordered,
            "ordering_cost": _money(r.ordering_cost), "total_cost": _money(r.total_cost),
            "service_level_achieved": r.service_level_achieved,
            "stock_series": r.stock, "lost_series": r.lost, "ordered_series": r.ordered,
        }
        for n in bt.STRATEGIES for pid, r in outcome.test[n].products.items()
    ])
    db.commit()
    report(ex["total"], ex["total"], "Backtest finished")
    return {"run_id": run_id, "products": len(products), "seconds": run_row.details["seconds"],
            "best": min(bt.STRATEGIES, key=lambda n: test_totals[n]["total_cost"]), "forecasts": fstats}


# ---------- reading ----------


def _visible(db: Session):
    return select(BacktestRun).where(BacktestRun.test_end <= clock_service.get_today(db))


def _status(db: Session, run: BacktestRun) -> tuple[str, JobRun | None]:
    job = db.get(JobRun, run.job_id) if run.job_id else None
    if job is None:
        return (JobStatus.SUCCEEDED.value if run.finished_at else JobStatus.FAILED.value), None
    return job.status.value, job


def summary_view(db: Session, run: BacktestRun) -> dict:
    status, job = _status(db, run)
    best = None
    if run.summary:
        best = min(run.summary, key=lambda n: run.summary[n]["totals"]["total_cost"])
    return {
        "id": run.id,
        "status": status,
        "job": job,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
        "tuning_start": run.tuning_start,
        "tuning_end": run.tuning_end,
        "test_start": run.test_start,
        "test_end": run.test_end,
        "product_count": run.product_count,
        "retrain_every_days": run.config.get("retrain_every_days"),
        "ordering_cost": run.config.get("ordering_cost"),
        "holding_cost_rate": run.config.get("holding_cost_rate"),
        "best_strategy": best,
        "error": job.error if job is not None and status == JobStatus.FAILED.value else None,
    }


def list_runs(db: Session, limit: int = 20) -> dict:
    runs = db.scalars(_visible(db).order_by(BacktestRun.id.desc()).limit(limit)).all()
    hidden = db.scalar(text("SELECT count(*) FROM backtest_runs WHERE test_end > :t"), {"t": clock_service.get_today(db)})
    return {"items": [summary_view(db, r) for r in runs], "hidden_future_runs": int(hidden or 0),
            "active_job": _active_job(db)}


def get_visible(db: Session, run_id: int) -> BacktestRun:
    run = db.scalar(_visible(db).where(BacktestRun.id == run_id))
    if run is None:
        raise NotFoundError("Backtest run not found.", code="backtest_not_found")
    return run


def get_run(db: Session, run_id: int) -> dict:
    run = get_visible(db, run_id)
    return {
        **summary_view(db, run),
        "config": run.config,
        "tuning": run.tuning,
        "summary": run.summary,
        "summary_text": run.summary_text,
        "details": run.details,
        "strategies": [{"key": n, "label": bt.LABELS[n]} for n in bt.STRATEGIES],
        "assumptions": ASSUMPTIONS,
        "demand_note": DEMAND_NOTE,
        "currency": business.currency(),
    }


RESULT_FIELDS = (
    "units_demanded", "units_sold", "units_lost", "fill_rate", "stockout_days", "revenue", "lost_revenue",
    "lost_margin", "avg_inventory_units", "avg_inventory_value", "holding_cost", "orders", "units_ordered",
    "ordering_cost", "total_cost", "service_level_achieved", "starting_stock",
)


def product_table(db: Session, run_id: int) -> dict:
    run = get_visible(db, run_id)
    rows = db.execute(
        select(BacktestResult, Product.sku, Product.name)
        .join(Product, Product.id == BacktestResult.product_id)
        .where(BacktestResult.run_id == run.id)
    ).all()
    by_pid: dict[int, dict] = {}
    for res, sku, name in rows:
        item = by_pid.setdefault(res.product_id, {"product_id": res.product_id, "sku": sku, "name": name, "metrics": {}})
        item["metrics"][res.strategy.value] = {f: getattr(res, f) for f in RESULT_FIELDS}
    items = []
    for item in by_pid.values():
        m = item["metrics"]
        if len(m) < len(bt.STRATEGIES):
            continue
        cost = {n: float(m[n]["total_cost"]) for n in bt.STRATEGIES}
        item["ml_saving_vs_ma"] = round(cost[bt.MA_ORDER_UP_TO] - cost[bt.ML_ORDER_UP_TO], 2)
        item["ml_saving_vs_fixed"] = round(cost[bt.FIXED_THRESHOLD] - cost[bt.ML_ORDER_UP_TO], 2)
        item["best_strategy"] = min(bt.STRATEGIES, key=lambda n: cost[n])
        items.append(item)
    items.sort(key=lambda r: r["ml_saving_vs_ma"], reverse=True)
    return {"run_id": run.id, "items": items, "currency": business.currency()}


def product_series(db: Session, run_id: int, product_id: int) -> dict:
    run = get_visible(db, run_id)
    results = db.scalars(select(BacktestResult).where(BacktestResult.run_id == run.id,
                                                      BacktestResult.product_id == product_id)).all()
    if not results:
        raise NotFoundError("This product is not in the backtest.", code="backtest_product_not_found")
    product = db.get(Product, product_id)
    days = bt.Period(run.test_start, run.test_end).days()
    return {
        "run_id": run.id,
        "product_id": product_id,
        "sku": product.sku if product else None,
        "name": product.name if product else None,
        "days": days,
        "strategies": {
            r.strategy.value: {"stock": r.stock_series, "lost": r.lost_series, "ordered": r.ordered_series,
                               "stockout_days": r.stockout_days, "total_cost": r.total_cost}
            for r in results
        },
    }
