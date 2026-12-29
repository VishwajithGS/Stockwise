"""Decision engines (Phase 5): reorder, stockout risk and dead stock recommendations.

compute()  applies the pure formulas in decisions.py to the inputs loaded by
           decision_inputs.py, for every active product (or one product).
generate() stores the results as recommendations and syncs the alerts. It runs as
           the `decisions.generate` job, chained after the forecasts on every clock
           advance and reset, so "today" can't move while it runs.

Everything else here reads those tables or acts on a recommendation (dismiss,
recalculate with another service level, turn reorders into DRAFT purchase orders).
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from datetime import timedelta

import numpy as np
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models.decision import Recommendation
from app.models.enums import RecommendationStatus as RS, RecommendationType as RT
from app.models.job_run import JobRun
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.purchase_order import PurchaseOrderItemIn, PurchaseOrderWrite
from app.services import alert_service, clock_service, decision_inputs, decisions, job_service, purchase_order_service
from app.services.decision_inputs import Inputs
from app.services.decisions import ReorderInputs
from app.services.inventory_health import HealthStatus

logger = logging.getLogger(__name__)

DECISIONS_JOB = "decisions.generate"
MAX_PO_LINES = 200  # the purchase order schema's limit
SORTS = {"urgency", "value", "quantity", "name"}


# ---------- computing ----------


def _arrivals_within(inputs: Inputs, pid: int, days: int) -> tuple[np.ndarray, int]:
    arr = np.zeros(days)
    for day, qty in inputs.arrivals.get(pid, []):
        offset = (day - inputs.today).days
        if 1 <= offset <= days:
            arr[offset - 1] += qty
    return arr, int(arr.sum())


def compute(inputs: Inputs) -> list[dict]:
    """One result per active product: reorder breakdown, stockout risk, dead stock."""
    fast = inputs.fast
    names = {int(r.product_id): (r.sku, r.name) for r in inputs.products.itertuples(index=False)}
    out = []
    for r in inputs.products.itertuples(index=False):
        pid = int(r.product_id)
        demand = inputs.demand.get(pid)
        if demand is None:
            continue
        stock = int(r.current_stock)
        unit_cost, price = float(r.unit_cost), float(r.unit_price)
        result = {"product_id": pid, "sku": r.sku, "name": r.name, "supplier_id": r.supplier_id,
                  "supplier_name": r.supplier_name, "current_stock": stock, "unit_cost": unit_cost,
                  "unit_price": price, "demand_source": demand.source, "group": demand.group,
                  "reorder": None, "risk": None, "dead": None}

        # Reorder and stockout risk need a supplier (its lead time).
        if r.supplier_id is not None:
            lead = decisions.lead_time_days(float(r.avg_lead_time_days))
            review = int(r.review_period_days)
            period = decisions.protection_period(lead, review)
            b = decisions.reorder(ReorderInputs(
                forecast_over_period=round(demand.over(period), 2), sigma=round(demand.sigma, 4),
                lead_time_days=lead, review_period_days=review, service_level=float(r.service_level),
                current_stock=stock, on_order=inputs.on_order.get(pid, 0), in_draft=inputs.in_draft.get(pid, 0),
                demand_source=demand.source,
            ))
            rop = decisions.reorder_point(demand.over(lead), demand.sigma, lead, float(r.service_level))
            drivers = decision_inputs.drivers_for(inputs, pid, period)
            result["reorder"] = {
                "breakdown": b,
                "reorder_point": rop,
                "below_reorder_point": stock + b["inputs"]["on_order"] < rop,
                "order_value": round(b["order_quantity"] * unit_cost, 2),
                "period_from": (inputs.today + timedelta(days=1)).isoformat(),
                "period_to": (inputs.today + timedelta(days=period)).isoformat(),
                "drafts": inputs.drafts.get(pid, []),
                "drivers": drivers,
                "explanation": decisions.explain_reorder(b, drivers),
            }

            arrivals, arriving = _arrivals_within(inputs, pid, lead)
            avg = demand.avg_daily()
            if avg > 0:
                so = decisions.stockout_probability(demand.sample(lead, seed=decisions.SEED + pid), stock, arrivals)
            else:
                so = {"probability": 0.0, "expected_lost_units": 0.0}
            level = decisions.risk_level(so["probability"])
            cover = decisions.days_of_cover(stock, avg)
            result["risk"] = {
                "probability": round(so["probability"], 4),
                "level": level,
                "expected_lost_units": round(so["expected_lost_units"], 2),
                "expected_lost_revenue": round(so["expected_lost_units"] * price, 2),
                "lead_time_days": lead,
                "days_of_cover": round(cover, 1) if cover is not None else None,
                "avg_daily_forecast": round(avg, 2),
                "arriving_units": arriving,
                "samples": decisions.N_SAMPLES,
                "explanation": decisions.explain_stockout(so["probability"], level, stock, lead, cover, arriving),
            }

        h = inputs.health.get(pid)
        status = h["status"].value if h and isinstance(h["status"], HealthStatus) else (h or {}).get("status")
        if stock > 0 and status in ("DEAD", "OVERSTOCKED"):
            partner = decisions.bundle_partner(pid, inputs.rules, fast)
            if partner:
                partner["sku"], partner["name"] = names.get(partner["product_id"], ("?", "?"))
            action = decisions.dead_stock_action(status, partner)
            last = inputs.last_sale.get(pid)
            since = (inputs.today - last).days if last else None
            f30 = demand.over(decisions.FORECAST_DAYS_FOR_DEAD_STOCK)
            value = round(stock * unit_cost, 2)
            result["dead"] = {
                "action": action,
                "status": status,
                "days_since_last_sale": since,
                "sell_through": h.get("sell_through"),
                "forecast_30": round(f30, 1),
                "excess_units": round(decisions.excess_units(stock, f30), 1),
                "value_tied_up": value,
                "partner": partner,
                "basket_computed_for": inputs.basket_computed_for.isoformat() if inputs.basket_computed_for else None,
                "explanation": decisions.explain_dead_stock(
                    action, status, stock, since, f30, value, partner["name"] if partner else None
                ),
            }
        out.append(result)
    return out


# ---------- storing ----------


def _recommendations(results: list[dict], inputs: Inputs, job_id: int | None) -> list[Recommendation]:
    recs = []
    base = dict(timeline_id=inputs.timeline_id, created_for_date=inputs.today, job_id=job_id, status=RS.OPEN)
    for r in results:
        common = {"product_id": r["product_id"], "supplier_id": r["supplier_id"]}
        ro, risk, dead = r["reorder"], r["risk"], r["dead"]
        if ro and ro["breakdown"]["order_quantity"] > 0:
            details = {**{k: v for k, v in ro.items() if k != "explanation"},
                       "order_quantity": ro["breakdown"]["order_quantity"], "risk": risk,
                       "unit_cost": r["unit_cost"], "is_synthetic_cost": True}
            recs.append(Recommendation(**base, **common, type=RT.REORDER,
                                       priority=risk["probability"] if risk else 0.0,
                                       value=ro["order_value"], details=details, explanation=ro["explanation"]))
        if risk and risk["level"] in ("HIGH", "MEDIUM"):
            recs.append(Recommendation(**base, **common, type=RT.STOCKOUT_RISK, priority=risk["probability"],
                                       value=risk["expected_lost_revenue"],
                                       details={k: v for k, v in risk.items() if k != "explanation"},
                                       explanation=risk["explanation"]))
        if dead and dead["action"]:
            recs.append(Recommendation(**base, **common, type=RT.DEAD_STOCK, priority=dead["value_tied_up"],
                                       value=dead["value_tied_up"],
                                       details={k: v for k, v in dead.items() if k != "explanation"},
                                       explanation=dead["explanation"]))
    return recs


def generate(db: Session, job_id: int | None = None, progress=None) -> dict:
    """Recompute every recommendation and alert as of today. Commits."""
    report = progress or (lambda *_: None)
    report(0, 3, "Loading stock, forecasts and orders")
    inputs = decision_inputs.load(db)
    report(1, 3, f"Simulating demand for {len(inputs.products):,} products")
    results = compute(inputs)
    report(2, 3, "Saving recommendations and alerts")

    # OPEN suggestions are replaced; decided ones stay. A product decided today keeps
    # its decision: the same suggestion is not offered again until tomorrow.
    db.execute(delete(Recommendation).where(Recommendation.status == RS.OPEN))
    decided = set(
        db.execute(
            select(Recommendation.type, Recommendation.product_id).where(
                Recommendation.timeline_id == inputs.timeline_id,
                Recommendation.created_for_date == inputs.today,
                Recommendation.status != RS.OPEN,
            )
        ).all()
    )
    recs = [x for x in _recommendations(results, inputs, job_id) if (x.type, x.product_id) not in decided]
    db.add_all(recs)
    alerts = alert_service.sync(db, inputs, results)
    db.commit()
    counts = defaultdict(int)
    for x in recs:
        counts[x.type.value] += 1
    report(3, 3, "Done")
    return {
        "computed_for": inputs.today.isoformat(),
        "products": len(results),
        "recommendations": dict(counts),
        "alerts": alerts,
        "forecast_date": inputs.forecast_date.isoformat() if inputs.forecast_date else None,
    }


def require_decisions_enabled(db: Session) -> None:
    """Live mode: recommendations start at Go live (setup data is still incomplete)."""
    state = clock_service.get_state(db)
    if clock_service.is_live(db) and not state.setup_complete:
        raise ConflictError("Recommendations start when live setup is finished (Go live).", code="setup_not_complete")


def request_refresh(db: Session, user: User) -> JobRun:
    require_decisions_enabled(db)
    return job_service.enqueue(db, DECISIONS_JOB, {}, user)


# ---------- reading ----------


def _timeline(db: Session) -> int:
    state = clock_service.get_state(db)
    return state.timeline_id if state else 0


def _read(rec: Recommendation, product: Product, supplier: Supplier | None) -> dict:
    return {
        "id": rec.id,
        "type": rec.type,
        "status": rec.status,
        "created_for_date": rec.created_for_date,
        "product": {"id": product.id, "sku": product.sku, "name": product.name,
                    "current_stock": product.current_stock, "is_forecast_product": product.is_forecast_product},
        "supplier": {"id": supplier.id, "name": supplier.name} if supplier else None,
        "priority": rec.priority,
        "value": rec.value,
        "details": rec.details,
        "explanation": rec.explanation,
        "purchase_order_id": rec.purchase_order_id,
    }


def list_recommendations(
    db: Session, *, type: RT, status: RS = RS.OPEN, supplier_id: int | None = None, search: str | None = None,
    sort: str = "urgency", page: int = 1, page_size: int = 25,
) -> dict:
    if sort not in SORTS:
        raise BadRequestError(f"sort must be one of {', '.join(sorted(SORTS))}.", code="invalid_sort")
    timeline = _timeline(db)
    q = (
        select(Recommendation, Product, Supplier)
        .join(Product, Product.id == Recommendation.product_id)
        .outerjoin(Supplier, Supplier.id == Recommendation.supplier_id)
        .where(Recommendation.timeline_id == timeline, Recommendation.type == type, Recommendation.status == status)
    )
    if supplier_id is not None:
        q = q.where(Recommendation.supplier_id == supplier_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        q = q.where(or_(Product.sku.ilike(like), Product.name.ilike(like)))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    order = {
        "urgency": [Recommendation.priority.desc(), Recommendation.value.desc()],
        "value": [Recommendation.value.desc()],
        "quantity": [Recommendation.details["order_quantity"].as_integer().desc().nulls_last(), Recommendation.value.desc()],
        "name": [Product.name.asc()],
    }[sort]
    rows = db.execute(q.order_by(*order, Recommendation.id).offset((page - 1) * page_size).limit(page_size)).all()

    by_supplier = db.execute(
        select(Supplier.id, Supplier.name, func.count(Recommendation.id), func.coalesce(func.sum(Recommendation.value), 0))
        .join(Supplier, Supplier.id == Recommendation.supplier_id)
        .where(Recommendation.timeline_id == timeline, Recommendation.type == type, Recommendation.status == status)
        .group_by(Supplier.id, Supplier.name).order_by(Supplier.name)
    ).all()
    return {
        "items": [_read(rec, p, s) for rec, p, s in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "by_supplier": [{"id": i, "name": n, "count": c, "value": round(float(v), 2)} for i, n, c, v in by_supplier],
        **status_summary(db),
    }


def status_summary(db: Session) -> dict:
    timeline = _timeline(db)
    today = clock_service.get_today(db)
    computed_for = db.scalar(
        select(func.max(Recommendation.created_for_date)).where(
            Recommendation.timeline_id == timeline, Recommendation.status == RS.OPEN
        )
    )
    counts = dict(
        db.execute(
            select(Recommendation.type, func.count()).where(
                Recommendation.timeline_id == timeline, Recommendation.status == RS.OPEN
            ).group_by(Recommendation.type)
        ).all()
    )
    last_run = db.scalar(
        select(JobRun).where(JobRun.type == DECISIONS_JOB).order_by(JobRun.id.desc()).limit(1)
    )
    return {
        "today": today,
        "computed_for": computed_for,
        "is_stale": computed_for is not None and computed_for < today,
        "counts": {t.value: int(counts.get(t, 0)) for t in RT},
        "last_run": last_run,
    }


def _get(db: Session, rec_id: int) -> Recommendation:
    rec = db.get(Recommendation, rec_id)
    if rec is None or rec.timeline_id != _timeline(db):
        raise NotFoundError("Recommendation not found.")
    return rec


def get_recommendation(db: Session, rec_id: int) -> dict:
    rec = _get(db, rec_id)
    return _read(rec, db.get(Product, rec.product_id), db.get(Supplier, rec.supplier_id) if rec.supplier_id else None)


def recalculate(db: Session, rec_id: int, service_level: float) -> dict:
    """The reorder formula again with another service level, on the stored inputs
    (pure: nothing is saved). Powers the service-level slider."""
    rec = _get(db, rec_id)
    if rec.type != RT.REORDER:
        raise BadRequestError("Only reorder recommendations can be recalculated.", code="not_reorder")
    stored = rec.details["breakdown"]["inputs"]
    try:
        b = decisions.reorder(ReorderInputs(**{**stored, "service_level": service_level}))
    except ValueError as exc:
        raise BadRequestError(str(exc), code="invalid_service_level") from exc
    unit_cost = float(rec.details.get("unit_cost", 0))
    return {
        "recommendation_id": rec.id,
        "service_level": service_level,
        "breakdown": b,
        "order_value": round(b["order_quantity"] * unit_cost, 2),
        "explanation": decisions.explain_reorder(b, rec.details.get("drivers") or []),
    }


def dismiss(db: Session, rec_id: int, user: User) -> dict:
    rec = _get(db, rec_id)
    if rec.status != RS.OPEN:
        raise ConflictError(f"This recommendation is already {rec.status.value}.", code="not_open")
    rec.status = RS.DISMISSED
    rec.decided_by = user.id
    rec.decided_at = clock_service.get_now(db)
    db.commit()
    return get_recommendation(db, rec.id)


def create_purchase_orders(db: Session, items: list[tuple[int, int | None]], user: User) -> dict:
    """Turn OPEN reorder recommendations into DRAFT purchase orders, one per supplier
    (split at 200 lines), in one transaction. Quantities may be changed."""
    clock_service.require_clock_idle(db)
    ids = [i for i, _ in items]
    if len(set(ids)) != len(ids):
        raise BadRequestError("Each recommendation can appear only once.", code="duplicate_recommendation")
    timeline = _timeline(db)
    recs = {
        r.id: r for r in db.scalars(
            select(Recommendation).where(Recommendation.id.in_(ids)).with_for_update()
        )
    }
    missing = [i for i in ids if i not in recs or recs[i].timeline_id != timeline]
    if missing:
        raise NotFoundError("Recommendation not found.", details={"ids": missing})
    bad = [i for i in ids if recs[i].type != RT.REORDER or recs[i].status != RS.OPEN]
    if bad:
        raise ConflictError("Only open reorder recommendations can become purchase orders.",
                            code="not_open_reorder", details={"ids": bad})
    no_supplier = [i for i in ids if recs[i].supplier_id is None]
    if no_supplier:
        raise BadRequestError("Some products have no supplier.", code="no_supplier", details={"ids": no_supplier})

    by_supplier: dict[int, list[tuple[Recommendation, int]]] = defaultdict(list)
    for rec_id, qty in items:
        rec = recs[rec_id]
        quantity = int(qty) if qty is not None else int(rec.details["order_quantity"])
        if quantity < 1:
            raise BadRequestError("Quantities must be at least 1.", code="invalid_quantity", details={"id": rec_id})
        by_supplier[rec.supplier_id].append((rec, quantity))

    today = clock_service.get_today(db)
    now = clock_service.get_now(db)
    created = []
    for supplier_id, lines in sorted(by_supplier.items()):
        chunks = math.ceil(len(lines) / MAX_PO_LINES)
        for k in range(chunks):
            chunk = lines[k * MAX_PO_LINES:(k + 1) * MAX_PO_LINES]
            note = f"From reorder recommendations for {today.isoformat()}" + (f" (part {k + 1} of {chunks})" if chunks > 1 else "")
            po = purchase_order_service.add_draft(
                db,
                PurchaseOrderWrite(supplier_id=supplier_id, notes=note,
                                   items=[PurchaseOrderItemIn(product_id=r.product_id, quantity=q) for r, q in chunk]),
                user,
                note="Created from recommendations",
            )
            for r, q in chunk:
                r.status = RS.ACCEPTED
                r.purchase_order_id = po.id
                r.decided_by = user.id
                r.decided_at = now
                r.details = {**r.details, "accepted_quantity": q}
            created.append(po.id)
    db.commit()
    return {
        "purchase_orders": [purchase_order_service.get_purchase_order(db, i) for i in created],
        "recommendations": len(ids),
    }


def product_decision(db: Session, product_id: int) -> dict:
    """Live status, risk and current recommendations for one product (computed now
    for that product only; the same formulas and seeds as the daily run)."""
    product = db.get(Product, product_id)
    if product is None:
        raise NotFoundError("Product not found.")
    inputs = decision_inputs.load(db, [product_id])
    results = compute(inputs)
    result = results[0] if results else None
    h = inputs.health.get(product_id)
    open_recs = [
        get_recommendation(db, r.id) for r in db.scalars(
            select(Recommendation).where(
                Recommendation.product_id == product_id, Recommendation.timeline_id == _timeline(db),
                Recommendation.status == RS.OPEN,
            ).order_by(Recommendation.type)
        )
    ]
    return {
        "product_id": product_id,
        "today": inputs.today,
        "is_active": product.is_active,
        "health_status": (h["status"].value if isinstance(h["status"], HealthStatus) else h["status"]) if h else None,
        "days_of_cover_open_days": h["days_of_cover"] if h else None,
        "demand_source": result["demand_source"] if result else None,
        "reorder": result["reorder"] if result else None,
        "risk": result["risk"] if result else None,
        "dead": result["dead"] if result else None,
        "open_recommendations": open_recs,
    }
