"""Market basket analysis: queue runs, store their rules, serve them.

A run (job type analytics.market_basket, app/jobs/analytics_jobs.py) mines rules
from invoices up to simulated today and stores them in association_rules with the
job id and computed_for = that date. The job holds the clock lock, so the cutoff
can't move while it runs.

Only the latest successful run that belongs to the current timeline
(result.timeline_id = simulation_state.timeline_id) and was computed for a date on
or before today is served. A new timeline also deletes all rules. Rules from the
last KEEP_RUNS runs are kept; older ones are deleted when a run finishes.
"""

from collections.abc import Callable
from datetime import date

import pandas as pd
from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, NotFoundError
from app.ml import basket
from app.ml.basket import BasketParams
from app.models.analytics import AssociationRule
from app.models.enums import JobStatus
from app.models.job_run import JobRun
from app.models.product import Product
from app.models.user import User
from app.services import clock_service, job_service

BASKET_JOB = "analytics.market_basket"
KEEP_RUNS = 5
RULE_SORTS = {"lift", "confidence", "support", "leverage"}
FREQUENTLY_BOUGHT_LIMIT = 5

ProgressFn = Callable[[int, int | None, str | None], None]


# ---------- running ----------


def request_run(db: Session, params: BasketParams, user: User) -> JobRun:
    return job_service.enqueue(db, BASKET_JOB, params.as_dict(), user)


def run(db: Session, job_id: int, params: BasketParams, progress: ProgressFn | None = None) -> dict:
    """Mine and store the rules for simulated today. Commits."""
    report = progress or (lambda *_: None)
    cutoff = clock_service.get_today(db)
    state = clock_service.ensure_state(db)
    timeline_id = state.timeline_id
    first, last = basket.window(cutoff, params.lookback_days)

    report(0, 4, f"Loading invoices {first.isoformat()} to {last.isoformat()}")
    lines = basket.load_invoice_lines(db, cutoff, params.lookback_days)
    report(1, 4, f"Building baskets from {len(lines):,} invoice lines")
    baskets = basket.build_baskets(lines, params.min_product_invoices)
    report(2, 4, f"Mining {baskets.n_baskets:,} baskets x {baskets.n_products:,} products")
    rules = basket.mine_rules(baskets, params)
    report(3, 4, f"Saving {len(rules):,} rules")

    if len(rules):
        db.execute(insert(AssociationRule), _rule_rows(rules, job_id, cutoff))
    _prune_old_runs(db, keep_job_id=job_id)
    db.commit()
    report(4, 4, f"{len(rules):,} rules")

    return {
        "computed_for": cutoff.isoformat(),
        "timeline_id": timeline_id,
        "window_from": first.isoformat(),
        "window_to": last.isoformat(),
        "baskets": baskets.n_baskets,
        "invoice_lines": baskets.n_lines,
        "products_seen": baskets.n_products_seen,
        "products_used": baskets.n_products,
        "rules": len(rules),
        "params": params.as_dict(),
    }


def _rule_rows(rules: pd.DataFrame, job_id: int, cutoff: date) -> list[dict]:
    return [
        {
            "job_id": job_id,
            "computed_for": cutoff,
            "antecedent_ids": list(r.antecedents),
            "consequent_ids": list(r.consequents),
            "size": int(r.size),
            "support": float(r.support),
            "confidence": float(r.confidence),
            "lift": float(r.lift),
            "leverage": float(r.leverage),
            "conviction": None if r.conviction is None or pd.isna(r.conviction) else float(r.conviction),
            "antecedent_support": float(r.antecedent_support),
            "consequent_support": float(r.consequent_support),
        }
        for r in rules.itertuples(index=False)
    ]


def _prune_old_runs(db: Session, keep_job_id: int) -> None:
    """Keep the rules of the newest KEEP_RUNS runs (this one included)."""
    job_ids = sorted(
        set(db.scalars(select(AssociationRule.job_id).distinct())) | {keep_job_id}, reverse=True
    )
    stale = job_ids[KEEP_RUNS:]
    if stale:
        db.execute(delete(AssociationRule).where(AssociationRule.job_id.in_(stale)))


# ---------- reading ----------


def latest_run(db: Session) -> JobRun | None:
    """The newest successful run of the current timeline computed for a date on or
    before today (rules computed for a later date would use future data)."""
    state = clock_service.get_state(db)
    timeline_id = state.timeline_id if state else 0
    today = clock_service.get_today(db)
    return db.scalar(
        select(JobRun)
        .where(
            JobRun.type == BASKET_JOB,
            JobRun.status == JobStatus.SUCCEEDED,
            JobRun.result["timeline_id"].as_integer() == timeline_id,
            JobRun.result["computed_for"].as_string() <= today.isoformat(),
        )
        .order_by(JobRun.id.desc())
        .limit(1)
    )


def status(db: Session) -> dict:
    today = clock_service.get_today(db)
    run_ = latest_run(db)
    active = db.scalar(
        select(JobRun)
        .where(JobRun.type == BASKET_JOB, JobRun.status.in_(job_service.ACTIVE))
        .order_by(JobRun.id.desc())
        .limit(1)
    )
    last = db.scalar(select(JobRun).where(JobRun.type == BASKET_JOB).order_by(JobRun.id.desc()).limit(1))
    computed_for = date.fromisoformat(run_.result["computed_for"]) if run_ else None
    return {
        "today": today,
        "latest_run": run_,
        "computed_for": computed_for,
        "is_stale": computed_for is not None and computed_for < today,
        "summary": run_.result if run_ else None,
        "active_job": active,
        "last_job": last,
        "defaults": BasketParams().as_dict(),
    }


def _products(db: Session, ids: set[int]) -> dict[int, Product]:
    if not ids:
        return {}
    return {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(ids)))}


def _with_products(db: Session, rules: list[AssociationRule]) -> list[dict]:
    ids = {i for r in rules for i in (*r.antecedent_ids, *r.consequent_ids)}
    products = _products(db, ids)

    def brief(pid: int) -> dict:
        p = products.get(pid)
        return {"id": pid, "sku": p.sku if p else "?", "name": p.name if p else "(deleted product)",
                "is_active": p.is_active if p else False}

    return [
        {
            "id": r.id,
            "antecedents": [brief(i) for i in r.antecedent_ids],
            "consequents": [brief(i) for i in r.consequent_ids],
            "size": r.size,
            "support": r.support,
            "confidence": r.confidence,
            "lift": r.lift,
            "leverage": r.leverage,
            "conviction": r.conviction,
            "antecedent_support": r.antecedent_support,
            "consequent_support": r.consequent_support,
        }
        for r in rules
    ]


def list_rules(
    db: Session,
    *,
    search: str | None = None,
    product_id: int | None = None,
    min_lift: float | None = None,
    min_confidence: float | None = None,
    sort: str = "-lift",
    page: int = 1,
    page_size: int = 25,
) -> dict:
    field = sort.lstrip("-")
    if field not in RULE_SORTS:
        raise BadRequestError(
            f"Unknown sort '{sort}'. Use one of: {', '.join(sorted(RULE_SORTS))} (prefix - for descending).",
            code="invalid_sort",
        )
    run_ = latest_run(db)
    base = {"page": page, "page_size": page_size, "computed_for": None, "job_id": None}
    if run_ is None:
        return {"items": [], "total": 0, **base}

    conditions = [AssociationRule.job_id == run_.id]
    if min_lift is not None:
        conditions.append(AssociationRule.lift >= min_lift)
    if min_confidence is not None:
        conditions.append(AssociationRule.confidence >= min_confidence)
    if product_id is not None:
        conditions.append(
            or_(AssociationRule.antecedent_ids.any(product_id), AssociationRule.consequent_ids.any(product_id))
        )
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        ids = list(
            db.scalars(
                select(Product.id)
                .where(or_(Product.sku.ilike(pattern), Product.name.ilike(pattern)))
                .limit(500)
            )
        )
        if not ids:
            return {"items": [], "total": 0, **base, "computed_for": run_.result["computed_for"], "job_id": run_.id}
        conditions.append(
            or_(AssociationRule.antecedent_ids.overlap(ids), AssociationRule.consequent_ids.overlap(ids))
        )

    column = getattr(AssociationRule, field)
    order = column.desc() if sort.startswith("-") else column.asc()
    total = db.scalar(select(func.count(AssociationRule.id)).where(*conditions)) or 0
    rules = list(
        db.scalars(
            select(AssociationRule)
            .where(*conditions)
            .order_by(order, AssociationRule.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return {
        "items": _with_products(db, rules),
        "total": int(total),
        **base,
        "computed_for": run_.result["computed_for"],
        "job_id": run_.id,
    }


def frequently_bought_with(db: Session, product_id: int, limit: int = FREQUENTLY_BOUGHT_LIMIT) -> dict:
    """Rules "customers who buy this product also buy ...": the antecedent is
    exactly this one product. Strongest (lift) first."""
    if db.get(Product, product_id) is None:
        raise NotFoundError("Product not found.")
    run_ = latest_run(db)
    if run_ is None:
        return {"product_id": product_id, "computed_for": None, "items": []}
    rules = list(
        db.scalars(
            select(AssociationRule)
            .where(
                AssociationRule.job_id == run_.id,
                AssociationRule.antecedent_ids == [product_id],
            )
            .order_by(AssociationRule.lift.desc(), AssociationRule.confidence.desc(), AssociationRule.id)
            .limit(limit)
        )
    )
    return {
        "product_id": product_id,
        "computed_for": run_.result["computed_for"],
        "items": _with_products(db, rules),
    }
