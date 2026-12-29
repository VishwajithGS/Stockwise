"""Everything the decision engines need, as of simulated today (Phase 5).

This is the only database code behind the decisions; the formulas are in
decisions.py. Nothing after today is read:
  - forecasts: the latest stored forecast set made on or before today, targets after today
  - demand (moving-average fallback): the demand history (services.demand_source:
    historical_sales in simulation, recorded sales when live) up to the end of
    today, over the last 28 open days
  - stock, purchase orders, health metrics and basket rules as they are today

Purchase orders are counted on their PROMISED arrival date (expected_arrival): the
real date is hidden simulation truth and never used for decisions. ORDERED orders
already past their promise are assumed to arrive tomorrow.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta, timezone

import numpy as np
import pandas as pd
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.ml.calendar import planned_closed
from app.models.enums import PurchaseOrderStatus as S
from app.models.forecast import Forecast, ForecastExplanation, ModelRun, ProductForecastStat
from app.services import (
    analytics_service,
    basket_service,
    calendar_service,
    clock_service,
    decisions,
    demand_source,
    inventory_health,
)

HORIZON = 30
MA_OPEN_DAYS = decisions.MA_OPEN_DAYS
EXPLANATION_HORIZONS = (7, 14, 30)


@dataclass
class Demand:
    """A product's demand distribution for the next HORIZON calendar days."""

    days: list[date]
    p50: np.ndarray
    p10: np.ndarray | None  # forecast products only
    p90: np.ndarray | None
    sigma_daily: np.ndarray | None  # moving-average products: spread on open days, 0 on closed days
    sigma: float  # daily spread used by safety stock
    rho: float
    source: str  # decisions.DEMAND_FORECAST or DEMAND_MOVING_AVERAGE
    group: str | None = None
    model_name: str | None = None

    def over(self, n: int) -> float:
        """Expected units over the next n days (beyond the horizon: the average open day)."""
        if n <= len(self.p50):
            return float(self.p50[:n].sum())
        extra = n - len(self.p50)
        return float(self.p50.sum() + self.p50.mean() * extra)

    def avg_daily(self) -> float:
        return float(self.p50.mean()) if len(self.p50) else 0.0

    def sample(self, n_days: int, seed: int, n: int = decisions.N_SAMPLES) -> np.ndarray:
        k = min(n_days, len(self.p50))
        if self.p10 is not None and self.p90 is not None:
            return decisions.sample_demand(self.p50[:k], self.p10[:k], self.p90[:k], rho=self.rho, n=n, seed=seed)
        return decisions.sample_demand(self.p50[:k], sigma=self.sigma_daily[:k], rho=self.rho, n=n, seed=seed)


@dataclass
class Inputs:
    today: date
    timeline_id: int
    products: pd.DataFrame  # one row per active product (see PRODUCTS_SQL)
    demand: dict[int, Demand]
    on_order: dict[int, int]
    in_draft: dict[int, int]
    drafts: dict[int, list[int]]  # product -> DRAFT purchase order ids
    arrivals: dict[int, list[tuple[date, int]]]  # product -> (promised day, units), ORDERED
    overdue: list[dict]  # ORDERED purchase orders past their promised date
    health: dict[int, dict]
    last_sale: dict[int, date]
    rules: list[dict] = field(default_factory=list)
    basket_computed_for: date | None = None
    model_run_id: int | None = None
    forecast_date: date | None = None
    drivers: dict[tuple[int, int], list[str]] = field(default_factory=dict)
    fast: set[int] = field(default_factory=set)  # fast sellers (bundle partners), over ALL products


PRODUCTS_SQL = text(
    """
    SELECT p.id AS product_id, p.sku, p.name, p.current_stock, p.unit_cost, p.unit_price,
           p.service_level, p.review_period_days, p.is_forecast_product, p.is_synthetic_cost,
           p.supplier_id, s.name AS supplier_name, s.avg_lead_time_days
    FROM products p LEFT JOIN suppliers s ON s.id = p.supplier_id
    WHERE p.is_active {product_filter}
    ORDER BY p.id
    """
)


def future_days(today: date, n: int = HORIZON) -> list[date]:
    return [today + timedelta(days=i) for i in range(1, n + 1)]


def _forecast_demand(db: Session, today: date, ids: list[int] | None) -> tuple[dict, int | None, date | None, dict]:
    fdate = db.scalar(select(func.max(Forecast.forecast_date)).where(Forecast.forecast_date <= today))
    if fdate is None:
        return {}, None, None, {}
    run_id = db.scalar(select(func.max(Forecast.model_run_id)).where(Forecast.forecast_date == fdate))
    run = db.get(ModelRun, run_id)
    corr = (run.metrics or {}).get("error_correlation", {}) if run else {}
    q = select(Forecast.product_id, Forecast.target_date, Forecast.p10, Forecast.p50, Forecast.p90).where(
        Forecast.forecast_date == fdate, Forecast.target_date > today,
        Forecast.target_date <= today + timedelta(days=HORIZON),
    )
    if ids is not None:
        q = q.where(Forecast.product_id.in_(ids))
    rows = pd.DataFrame(db.execute(q).all(), columns=["product_id", "day", "p10", "p50", "p90"])
    sq = select(ProductForecastStat).where(ProductForecastStat.model_run_id == run_id)
    stats = {s.product_id: s for s in db.scalars(sq)}
    days = future_days(today)
    closed = np.array([planned_closed(d) for d in days])
    out = {}
    for pid, part in rows.groupby("product_id"):
        part = part.set_index("day").reindex(days)
        open_part = part[~closed & part["p50"].notna()]
        # A forecast made before today (e.g. forecasting was off for a few days) has no
        # rows for the last days: they get the average open-day forecast.
        fill = open_part[["p10", "p50", "p90"]].mean() if len(open_part) else pd.Series({"p10": 0, "p50": 0, "p90": 0})
        part = part.fillna(fill)
        part.loc[closed, ["p10", "p50", "p90"]] = 0.0
        s = stats.get(int(pid))
        group = s.product_group if s else None
        out[int(pid)] = Demand(
            days=days, p50=part["p50"].to_numpy(float), p10=part["p10"].to_numpy(float),
            p90=part["p90"].to_numpy(float), sigma_daily=None,
            sigma=float(s.daily_error_std) if s else 0.0,
            rho=float(corr.get(group, corr.get("all", decisions.DEFAULT_ERROR_CORRELATION))),
            source=decisions.DEMAND_FORECAST, group=group, model_name=s.model_name if s else None,
        )
    return out, run_id, fdate, corr


def _moving_average_demand(db: Session, today: date, ids: list[int], corr: dict) -> dict[int, Demand]:
    """Mean and spread of daily demand over the last 28 open days, carried forward on
    planned open days (the fallback for products without a forecast)."""
    open_days = calendar_service.last_open_days(db, today, MA_OPEN_DAYS)
    if not ids or not open_days:
        return {}
    rows = db.execute(
        demand_source.sql(
            db,
            """
            SELECT product_id, (sold_at AT TIME ZONE :tz)::date AS day, sum(quantity)::float AS units
            FROM {demand} d
            WHERE product_id = ANY(:ids) AND sold_at >= :t0 AND sold_at < :t1
            GROUP BY 1, 2
            """,
        ),
        demand_source.params(ids=ids, t0=clock_service.day_start(min(open_days)), t1=clock_service.visible_until(db)),
    ).all()
    df = pd.DataFrame(rows, columns=["product_id", "day", "units"])
    df = df[df["day"].isin(set(open_days))]
    table = df.pivot_table(index="product_id", columns="day", values="units", aggfunc="sum", fill_value=0.0)
    table = table.reindex(columns=open_days, fill_value=0.0)
    days = future_days(today)
    is_open = np.array([not planned_closed(d) for d in days], dtype=float)
    rho = float(corr.get("all", decisions.DEFAULT_ERROR_CORRELATION))
    out = {}
    for pid in ids:
        if pid in table.index:
            mean, std = decisions.moving_average(table.loc[pid].to_numpy(float))
        else:
            mean, std = 0.0, 0.0
        out[pid] = Demand(
            days=days, p50=mean * is_open, p10=None, p90=None, sigma_daily=std * is_open,
            sigma=std, rho=rho, source=decisions.DEMAND_MOVING_AVERAGE,
        )
    return out


def _purchase_orders(db: Session, today: date, ids: list[int] | None):
    rows = db.execute(
        text(
            """
            SELECT po.id, po.status, po.expected_arrival, po.supplier_id, s.name AS supplier_name,
                   i.product_id, i.quantity
            FROM purchase_orders po
            JOIN purchase_order_items i ON i.purchase_order_id = po.id
            JOIN suppliers s ON s.id = po.supplier_id
            WHERE po.status IN ('DRAFT', 'APPROVED', 'ORDERED')
            ORDER BY po.id
            """
        )
    ).all()
    on_order, in_draft = defaultdict(int), defaultdict(int)
    drafts, arrivals = defaultdict(list), defaultdict(list)
    overdue: dict[int, dict] = {}
    for r in rows:
        if ids is not None and r.product_id not in ids:
            continue
        if r.status == S.DRAFT.value:
            in_draft[r.product_id] += r.quantity
            drafts[r.product_id].append(r.id)
            continue
        on_order[r.product_id] += r.quantity
        if r.status == S.ORDERED.value and r.expected_arrival:
            day = max(r.expected_arrival, today + timedelta(days=1))
            arrivals[r.product_id].append((day, r.quantity))
            if r.expected_arrival < today:
                overdue.setdefault(r.id, {"purchase_order_id": r.id, "supplier_id": r.supplier_id,
                                          "supplier_name": r.supplier_name, "expected_arrival": r.expected_arrival,
                                          "days_late": (today - r.expected_arrival).days, "units": 0})
                overdue[r.id]["units"] += r.quantity
    return dict(on_order), dict(in_draft), dict(drafts), dict(arrivals), list(overdue.values())


def _last_sales(db: Session, today: date, ids: list[int] | None) -> dict[int, date]:
    rows = db.execute(
        text(
            """
            SELECT product_id, max(sold_at) AS last FROM sales
            WHERE sold_at < :t1 {f}
            GROUP BY product_id
            """.format(f="AND product_id = ANY(:ids)" if ids is not None else "")
        ),
        {"t1": clock_service.visible_until(db), **({"ids": ids} if ids is not None else {})},
    ).all()
    return {r.product_id: clock_service.local_date(r.last) for r in rows}


def _rules(db: Session) -> tuple[list[dict], date | None]:
    run = basket_service.latest_run(db)
    if run is None:
        return [], None
    rows = db.execute(
        text(
            """
            SELECT antecedent_ids, consequent_ids, lift, confidence, support FROM association_rules
            WHERE job_id = :job AND cardinality(antecedent_ids) = 1 AND cardinality(consequent_ids) = 1
            """
        ),
        {"job": run.id},
    ).mappings().all()
    return [dict(r) for r in rows], date.fromisoformat(run.result["computed_for"])


def _drivers(db: Session, run_id: int | None, fdate: date | None, ids: list[int] | None) -> dict:
    if run_id is None:
        return {}
    q = select(ForecastExplanation).where(
        ForecastExplanation.model_run_id == run_id, ForecastExplanation.forecast_date == fdate
    )
    if ids is not None:
        q = q.where(ForecastExplanation.product_id.in_(ids))
    out = {}
    for e in db.scalars(q):
        drivers = (e.explanation or {}).get("drivers") or []
        out[(e.product_id, e.horizon)] = [d["text"] for d in drivers[:3]]
    return out


def drivers_for(inputs: Inputs, product_id: int, period_days: int) -> list[str]:
    """Top forecast drivers from the explanation whose horizon is closest to the period."""
    h = min(EXPLANATION_HORIZONS, key=lambda x: (abs(x - period_days), x))
    return inputs.drivers.get((product_id, h), [])


def _fast_sellers(db: Session, today: date) -> set[int]:
    """Fast sellers over every active product: demand (sold + lost) in the dead-stock
    window, the same figure the health table uses. Used when loading one product."""
    days = calendar_service.last_open_days(db, today, inventory_health.DEAD_OPEN_DAYS)
    start = min(days)
    rows = db.execute(
        text(
            """
            SELECT p.id, coalesce(s.q, 0) + coalesce(l.q, 0) AS units
            FROM products p
            LEFT JOIN (SELECT product_id, sum(quantity) AS q FROM sales
                       WHERE sold_at >= :t0 AND sold_at < :t1 GROUP BY product_id) s ON s.product_id = p.id
            LEFT JOIN (SELECT product_id, sum(quantity) AS q FROM lost_sales
                       WHERE occurred_on >= :d0 AND occurred_on <= :today GROUP BY product_id) l ON l.product_id = p.id
            WHERE p.is_active
            """
        ),
        {"t0": clock_service.day_start(start), "t1": clock_service.day_start(today + timedelta(days=1)), "d0": start, "today": today},
    ).all()
    return decisions.fast_sellers({int(pid): float(u) for pid, u in rows})


def load(db: Session, product_ids: list[int] | None = None) -> Inputs:
    today = clock_service.get_today(db)
    state = clock_service.get_state(db)
    flt = "AND p.id = ANY(:ids)" if product_ids is not None else ""
    products = pd.DataFrame(
        db.execute(text(PRODUCTS_SQL.text.format(product_filter=flt)),
                   {"ids": product_ids} if product_ids is not None else {}).mappings().all()
    )
    if not products.empty:
        # A product without a supplier: keep None (pandas would make it NaN).
        has = products["supplier_id"].notna()
        for col, cast in (("supplier_id", int), ("avg_lead_time_days", float), ("supplier_name", str)):
            products[col] = pd.Series([cast(x) if h else None for x, h in zip(products[col], has)],
                                      index=products.index, dtype=object)
    ids = [int(x) for x in products["product_id"]] if not products.empty else []
    forecast, run_id, fdate, corr = _forecast_demand(db, today, ids if product_ids is not None else None)
    others = [pid for pid in ids if pid not in forecast]
    demand = {**forecast, **_moving_average_demand(db, today, others, corr)}
    on_order, in_draft, drafts, arrivals, overdue = _purchase_orders(db, today, set(ids) if product_ids is not None else None)
    health = {r["product_id"]: r for r in analytics_service.health_rows(db, product_ids[0] if product_ids and len(product_ids) == 1 else None)}
    rules, computed_for = _rules(db)
    return Inputs(
        today=today, timeline_id=state.timeline_id if state else 0, products=products, demand=demand,
        on_order=on_order, in_draft=in_draft, drafts=drafts, arrivals=arrivals, overdue=overdue,
        health=health, last_sale=_last_sales(db, today, product_ids), rules=rules,
        basket_computed_for=computed_for, model_run_id=run_id, forecast_date=fdate,
        drivers=_drivers(db, run_id, fdate, product_ids),
        fast=(
            decisions.fast_sellers({pid: float(h["demand_dead_window"]) for pid, h in health.items()})
            if product_ids is None else _fast_sellers(db, today)
        ),
    )
