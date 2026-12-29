"""Alerts (Phase 5): conditions that need attention, kept in step with each decisions run.

Each alert has a stable key (e.g. "STOCKOUT_RISK:product:12"). sync() compares the
conditions found today with the active alerts:
  - a new condition creates an alert (unread),
  - a continuing one updates its message and details (it stays read if it was read,
    unless its severity rose),
  - a condition that has gone away is resolved (resolved_on = today) and leaves the list.
So the same problem is never announced twice.

Types and severities (thresholds in ASSUMPTIONS.md section 11):
  STOCKOUT_RISK     per product with HIGH risk; CRITICAL when already out of stock
  REORDER_NOW       per supplier with products below their reorder point; WARNING
  DEAD_STOCK        per product with no demand in 90 open days and stock left; INFO
  OVERDUE_DELIVERY  per ORDERED purchase order past its promised date; WARNING

Read state is shared by the team (one is_read flag per alert). Sales staff see
stockout alerts only.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models.decision import Alert
from app.models.enums import AlertSeverity as Sev, AlertType as AT, Role
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User
from app.services import clock_service

SEVERITY_RANK = {Sev.CRITICAL: 0, Sev.WARNING: 1, Sev.INFO: 2}
STAFF_TYPES = (AT.STOCKOUT_RISK,)


def _fmt(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def conditions(inputs, results: list[dict]) -> dict[str, dict]:
    """Today's alert conditions, keyed by their stable key. Pure (given the inputs)."""
    out: dict[str, dict] = {}
    suppliers: dict[int, dict] = defaultdict(lambda: {"urgent": 0, "to_reorder": 0, "value": 0.0, "name": None})
    for r in results:
        risk, ro, dead = r["risk"], r["reorder"], r["dead"]
        if risk and risk["level"] == "HIGH":
            out_of_stock = r["current_stock"] <= 0
            out[f"STOCKOUT_RISK:product:{r['product_id']}"] = {
                "type": AT.STOCKOUT_RISK,
                "severity": Sev.CRITICAL if out_of_stock else Sev.WARNING,
                "product_id": r["product_id"],
                "message": (
                    f"{r['name']} is out of stock and demand is expected in the next {risk['lead_time_days']} days."
                    if out_of_stock else
                    f"{r['name']}: {risk['probability'] * 100:.0f}% chance of running out within "
                    f"{risk['lead_time_days']} days ({r['current_stock']:,} in stock)."
                ),
                "details": {"probability": risk["probability"], "lead_time_days": risk["lead_time_days"],
                            "current_stock": r["current_stock"], "days_of_cover": risk["days_of_cover"]},
            }
        if ro and r["supplier_id"] is not None and ro["breakdown"]["order_quantity"] > 0:
            s = suppliers[r["supplier_id"]]
            s["name"] = r["supplier_name"]
            s["to_reorder"] += 1
            s["value"] += ro["order_value"]
            s["urgent"] += 1 if ro["below_reorder_point"] else 0
        if dead and dead["status"] == "DEAD":
            what = {"BUNDLE": f"bundle it with {dead['partner']['name']}" if dead.get("partner") else "bundle it",
                    "DISCOUNT": "discount it"}.get(dead["action"], "stop reordering")
            out[f"DEAD_STOCK:product:{r['product_id']}"] = {
                "type": AT.DEAD_STOCK,
                "severity": Sev.INFO,
                "product_id": r["product_id"],
                "message": (
                    f"{r['name']}: no demand in the last 90 open days, {r['current_stock']:,} units "
                    f"(£{dead['value_tied_up']:,.2f} at synthetic cost) tied up. Suggested: {what}."
                ),
                "details": {"action": dead["action"], "value_tied_up": dead["value_tied_up"]},
            }
    for sid, s in suppliers.items():
        if s["urgent"] <= 0:
            continue
        out[f"REORDER_NOW:supplier:{sid}"] = {
            "type": AT.REORDER_NOW,
            "severity": Sev.WARNING,
            "supplier_id": sid,
            "message": (
                f"{s['name']}: {s['urgent']:,} products are below their reorder point "
                f"({s['to_reorder']:,} to reorder, about £{s['value']:,.2f} at synthetic cost)."
            ),
            "details": {"urgent": s["urgent"], "to_reorder": s["to_reorder"], "value": round(s["value"], 2)},
        }
    for o in inputs.overdue:
        po_number = f"PO-{o['purchase_order_id']:06d}"
        out[f"OVERDUE_DELIVERY:po:{o['purchase_order_id']}"] = {
            "type": AT.OVERDUE_DELIVERY,
            "severity": Sev.WARNING,
            "purchase_order_id": o["purchase_order_id"],
            "supplier_id": o["supplier_id"],
            "message": (
                f"{po_number} from {o['supplier_name']} was due on {_fmt(o['expected_arrival'])} "
                f"({o['days_late']} day{'s' if o['days_late'] != 1 else ''} late, {o['units']:,} units)."
            ),
            "details": {"expected_arrival": o["expected_arrival"].isoformat(), "days_late": o["days_late"],
                        "units": o["units"]},
        }
    return out


def sync(db: Session, inputs, results: list[dict]) -> dict:
    """Create, update and resolve alerts so they match today's conditions. Flushes."""
    today, timeline = inputs.today, inputs.timeline_id
    wanted = conditions(inputs, results)
    active = {
        a.key: a for a in db.scalars(
            select(Alert).where(Alert.timeline_id == timeline, Alert.resolved_on.is_(None))
        )
    }
    created = updated = resolved = 0
    for key, c in wanted.items():
        a = active.get(key)
        if a is None:
            db.add(Alert(timeline_id=timeline, key=key, created_for_date=today, last_seen_on=today,
                         is_read=False, **c))
            created += 1
            continue
        if SEVERITY_RANK[c["severity"]] < SEVERITY_RANK[a.severity]:
            a.is_read = False  # it got worse: announce it again
        a.severity, a.message, a.details, a.last_seen_on = c["severity"], c["message"], c["details"], today
        updated += 1
    for key, a in active.items():
        if key not in wanted:
            a.resolved_on = today
            resolved += 1
    db.flush()
    return {"created": created, "updated": updated, "resolved": resolved, "active": len(wanted)}


# ---------- reading ----------


def _visible(user: User):
    clauses = []
    if user.role == Role.SALES_STAFF:
        clauses.append(Alert.type.in_(STAFF_TYPES))
    return clauses


def _timeline(db: Session) -> int:
    state = clock_service.get_state(db)
    return state.timeline_id if state else 0


def list_alerts(db: Session, user: User, *, active: bool = True, type: AT | None = None,
                unread: bool | None = None, page: int = 1, page_size: int = 25) -> dict:
    q = select(Alert).where(Alert.timeline_id == _timeline(db), *_visible(user))
    q = q.where(Alert.resolved_on.is_(None) if active else Alert.resolved_on.is_not(None))
    if type is not None:
        q = q.where(Alert.type == type)
    if unread is not None:
        q = q.where(Alert.is_read.is_(not unread))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rank = case((Alert.severity == Sev.CRITICAL, 0), (Alert.severity == Sev.WARNING, 1), else_=2)
    rows = list(db.scalars(
        q.order_by(Alert.is_read, rank, Alert.created_for_date.desc(), Alert.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ))
    pids = {a.product_id for a in rows if a.product_id}
    sids = {a.supplier_id for a in rows if a.supplier_id}
    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(pids)))} if pids else {}
    suppliers = {s.id: s for s in db.scalars(select(Supplier).where(Supplier.id.in_(sids)))} if sids else {}
    items = []
    for a in rows:
        p, s = products.get(a.product_id), suppliers.get(a.supplier_id)
        items.append({
            "id": a.id, "type": a.type, "severity": a.severity, "message": a.message, "details": a.details,
            "is_read": a.is_read, "created_for_date": a.created_for_date, "last_seen_on": a.last_seen_on,
            "resolved_on": a.resolved_on,
            "product": {"id": p.id, "sku": p.sku, "name": p.name} if p else None,
            "supplier": {"id": s.id, "name": s.name} if s else None,
            "purchase_order_id": a.purchase_order_id,
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size, "unread": unread_count(db, user)}


def unread_count(db: Session, user: User) -> int:
    return int(db.scalar(
        select(func.count(Alert.id)).where(
            Alert.timeline_id == _timeline(db), Alert.resolved_on.is_(None), Alert.is_read.is_(False), *_visible(user)
        )
    ))


def mark_read(db: Session, user: User, alert_id: int) -> dict:
    a = db.scalar(select(Alert).where(Alert.id == alert_id, Alert.timeline_id == _timeline(db), *_visible(user)))
    if a is None:
        raise NotFoundError("Alert not found.")
    a.is_read = True
    db.commit()
    return {"id": a.id, "is_read": True, "unread": unread_count(db, user)}


def mark_all_read(db: Session, user: User) -> dict:
    db.execute(
        update(Alert).where(
            Alert.timeline_id == _timeline(db), Alert.resolved_on.is_(None), Alert.is_read.is_(False), *_visible(user)
        ).values(is_read=True).execution_options(synchronize_session=False)
    )
    db.commit()
    return {"unread": unread_count(db, user)}
