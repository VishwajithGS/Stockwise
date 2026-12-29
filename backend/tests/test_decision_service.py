"""Decision engines in the app (Phase 5): the daily decisions job, recommendations,
purchase orders from recommendations, alerts, the product view, the what-if API,
the job chain and the no-future-data rule.

The shop has no forecast products, so demand comes from the moving-average
fallback over historical_sales (the forecast path is tested at the end)."""

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest
from sqlalchemy import func, insert, select, update

from app.core.config import settings
from app.models import (
    Alert,
    Forecast,
    AlertType,
    HistoricalSale,
    JobRun,
    JobStatus,
    MovementReason,
    PurchaseOrder,
    Recommendation,
    RecommendationStatus,
    RecommendationType,
    Role,
    SimulationState,
    Supplier,
)
from app.models.analytics import AssociationRule
from app.ml.calendar import planned_closed
from app.services import (
    basket_service,
    calendar_service,
    clock_service,
    decision_inputs,
    decision_service,
    decisions,
    forecast_service,
)
from app.services.inventory_service import apply_stock_change
from tests.conftest import START, at
from tests.forecast_helpers import FAST_CONFIG, synthetic_daily

HISTORY_FROM = date(2010, 9, 1)
HISTORY_TO = date(2011, 2, 28)
DAILY = {"HOT": 20, "HOT2": 15, "WARM": 5}
WOBBLE = [-4, 2, 0, 3, -1]  # day-to-day variation, so the demand spread isn't zero


@pytest.fixture(autouse=True)
def decisions_on(monkeypatch):
    monkeypatch.setattr(settings, "DECISIONS_AFTER_CLOCK_JOBS", True)


@pytest.fixture
def owner(make_user):
    return make_user(Role.OWNER)


@pytest.fixture
def manager(make_user):
    return make_user(Role.INVENTORY_MANAGER)


@pytest.fixture
def staff(make_user):
    return make_user(Role.SALES_STAFF)


@pytest.fixture
def shop(db, make_product, history_span):
    """Alpha (lead 3) supplies HOT, HOT2 and DEAD; Beta (lead 5) supplies WARM.
    Demand every open day from Sep 2010 to Feb 2011; DEAD sold once, long ago."""
    alpha = Supplier(name="Alpha", avg_lead_time_days=3, lead_time_std_days=0, is_synthetic=True)
    beta = Supplier(name="Beta", avg_lead_time_days=5, lead_time_std_days=0, is_synthetic=True)
    db.add_all([alpha, beta])
    db.commit()
    p = {
        "HOT": make_product(sku="HOT", name="Hot mug", supplier_id=alpha.id, is_synthetic_cost=True),
        "HOT2": make_product(sku="HOT2", name="Second mug", supplier_id=alpha.id, is_synthetic_cost=True),
        "WARM": make_product(sku="WARM", name="Warm scarf", supplier_id=beta.id, is_synthetic_cost=True),
        "DEAD": make_product(sku="DEAD", name="Dusty lamp", supplier_id=alpha.id, is_synthetic_cost=True),
    }
    rows, n = [], 0
    day = HISTORY_FROM
    while day <= HISTORY_TO:
        if not planned_closed(day):
            for sku, qty in DAILY.items():
                n += 1
                q = qty + WOBBLE[day.toordinal() % 5] * qty // 10
                rows.append({"product_id": p[sku].id, "invoice_no": f"D{n}", "sold_at": at(day, 10),
                             "quantity": q, "unit_price": Decimal("2.50")})
        day += timedelta(days=1)
    rows.append({"product_id": p["DEAD"].id, "invoice_no": "OLD1", "sold_at": at(date(2010, 3, 1), 10),
                 "quantity": 3, "unit_price": Decimal("2.50")})
    db.execute(insert(HistoricalSale), rows)
    calendar_service.rebuild_store_days(db)
    db.commit()
    return {"alpha": alpha, "beta": beta, **p}


@pytest.fixture
def started(client, shop, owner, headers_for, db):
    """The timeline starts on START; then HOT and HOT2 run low and DEAD holds stock."""
    r = client.post("/api/simulation/start-date", json={"start_date": START.isoformat(), "confirm": True},
                    headers=headers_for(owner))
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "SUCCEEDED", r.json()
    db.expire_all()
    set_stock(db, shop["HOT"], 10)
    set_stock(db, shop["HOT2"], 12)
    set_stock(db, shop["DEAD"], 50)
    return shop


def set_stock(db, product, level):
    db.refresh(product)
    change = level - product.current_stock
    if change:
        apply_stock_change(db, product_id=product.id, change=change, reason=MovementReason.ADJUSTMENT,
                           note="test")
        db.commit()


def generate(db):
    db.expire_all()
    return decision_service.generate(db)


def recs(db, type_=None, status=RecommendationStatus.OPEN):
    db.expire_all()
    q = select(Recommendation).where(Recommendation.status == status)
    if type_ is not None:
        q = q.where(Recommendation.type == type_)
    return list(db.scalars(q.order_by(Recommendation.id)))


def rec_for(db, product, type_):
    return next(r for r in recs(db, type_) if r.product_id == product.id)


def alerts(db, active=True):
    db.expire_all()
    q = select(Alert).where(Alert.resolved_on.is_(None) if active else Alert.resolved_on.is_not(None))
    return list(db.scalars(q.order_by(Alert.id)))


def advance(client, headers, days):
    r = client.post("/api/simulation/advance", json={"days": days}, headers=headers)
    assert r.status_code == 202, r.text
    return r.json()


# ---------- generating ----------


def test_generate_reorders_risks_and_dead_stock(db, started):
    summary = generate(db)
    assert summary["computed_for"] == START.isoformat()
    hot = rec_for(db, started["HOT"], RecommendationType.REORDER)
    b = hot.details["breakdown"]
    # Moving-average demand: 20 a day on open days over the next 3 + 7 days.
    assert b["inputs"]["demand_source"] == decisions.DEMAND_MOVING_AVERAGE
    assert b["protection_period_days"] == 10
    assert b["inputs"]["current_stock"] == 10
    assert b["order_quantity"] > 0 and hot.supplier_id == started["alpha"].id
    assert "moving average" in hot.explanation
    assert hot.details["is_synthetic_cost"] is True

    risk = rec_for(db, started["HOT"], RecommendationType.STOCKOUT_RISK)
    assert risk.details["level"] == "HIGH" and risk.details["probability"] > 0.9

    dead = rec_for(db, started["DEAD"], RecommendationType.DEAD_STOCK)
    assert dead.details["status"] == "DEAD" and dead.details["value_tied_up"] == 50.0
    # No basket run: nothing to bundle with, so the suggestion is not BUNDLE.
    assert dead.details["action"] in ("DISCOUNT", "STOP_REORDERING") and dead.details["partner"] is None
    # DEAD has no demand: no reorder and no stockout risk.
    assert not [r for r in recs(db) if r.product_id == started["DEAD"].id and r.type != RecommendationType.DEAD_STOCK]


def test_stored_breakdown_matches_the_pure_formula(db, started):
    generate(db)
    for rec in recs(db, RecommendationType.REORDER):
        b = rec.details["breakdown"]
        again = decisions.reorder(decisions.ReorderInputs(**b["inputs"]))
        assert again == b
        i = b["inputs"]
        assert b["order_quantity"] == max(0, -(-(b["target"] - i["current_stock"] - i["on_order"] - i["in_draft"]) // 1))


def test_dead_stock_bundle_partner_from_basket_rules(db, started):
    run = JobRun(type=basket_service.BASKET_JOB, status=JobStatus.SUCCEEDED, params={},
                 result={"timeline_id": clock_service.get_state(db).timeline_id, "computed_for": START.isoformat()})
    db.add(run)
    db.flush()
    rule = dict(job_id=run.id, computed_for=START, size=2, support=0.01, leverage=0.001, conviction=None,
                antecedent_support=0.02, consequent_support=0.1)
    db.add_all([
        AssociationRule(**rule, antecedent_ids=[started["DEAD"].id], consequent_ids=[started["HOT"].id],
                        confidence=0.4, lift=3.0),
        # Stronger, but WARM is not a fast seller (HOT is the top 20% of 3 sellers).
        AssociationRule(**rule, antecedent_ids=[started["WARM"].id], consequent_ids=[started["DEAD"].id],
                        confidence=0.5, lift=9.0),
    ])
    db.commit()
    generate(db)
    dead = rec_for(db, started["DEAD"], RecommendationType.DEAD_STOCK)
    assert dead.details["action"] == "BUNDLE"
    assert dead.details["partner"]["product_id"] == started["HOT"].id
    assert "Hot mug" in dead.explanation
    # The product view uses the same fast sellers as the daily run.
    view = decision_service.product_decision(db, started["DEAD"].id)
    assert view["dead"]["partner"]["product_id"] == started["HOT"].id


def test_rules_computed_for_a_later_day_are_ignored(db, started):
    run = JobRun(type=basket_service.BASKET_JOB, status=JobStatus.SUCCEEDED, params={},
                 result={"timeline_id": clock_service.get_state(db).timeline_id,
                         "computed_for": (START + timedelta(days=5)).isoformat()})
    db.add(run)
    db.flush()
    db.add(AssociationRule(job_id=run.id, computed_for=START + timedelta(days=5), size=2, support=0.01,
                           leverage=0.001, conviction=None, antecedent_support=0.02, consequent_support=0.1,
                           antecedent_ids=[started["DEAD"].id], consequent_ids=[started["HOT"].id],
                           confidence=0.4, lift=3.0))
    db.commit()
    generate(db)
    assert rec_for(db, started["DEAD"], RecommendationType.DEAD_STOCK).details["action"] != "BUNDLE"


def test_future_demand_changes_nothing(db, started):
    generate(db)
    before = {(r.type, r.product_id): (r.details, r.explanation) for r in recs(db)}
    # Huge demand after today, for every product.
    rows = [{"product_id": started[s].id, "invoice_no": f"F{i}{s}", "sold_at": at(START + timedelta(days=i), 9),
             "quantity": 10_000, "unit_price": Decimal("2.50")}
            for i in range(1, 40) for s in ("HOT", "HOT2", "WARM", "DEAD")]
    db.execute(insert(HistoricalSale), rows)
    db.commit()
    generate(db)
    after = {(r.type, r.product_id): (r.details, r.explanation) for r in recs(db)}
    assert after == before


def test_regenerating_replaces_open_recommendations(db, started):
    generate(db)
    first = {r.id for r in recs(db)}
    generate(db)
    second = recs(db)
    assert first.isdisjoint({r.id for r in second})
    assert len(second) == len(first)


# ---------- the API ----------


def test_list_status_and_roles(client, db, started, manager, staff, headers_for):
    generate(db)
    h = headers_for(manager)
    r = client.get("/api/recommendations", params={"type": "REORDER"}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["computed_for"] == START.isoformat() and body["is_stale"] is False
    assert {i["product"]["sku"] for i in body["items"]} >= {"HOT", "HOT2"}
    assert {s["name"] for s in body["by_supplier"]} >= {"Alpha"}
    assert body["counts"]["DEAD_STOCK"] == 1

    r = client.get("/api/recommendations", params={"type": "REORDER", "supplier_id": started["beta"].id,
                                                    "search": "mug"}, headers=h)
    assert r.json()["items"] == []
    assert client.get("/api/recommendations", params={"sort": "nope"}, headers=h).status_code == 400
    assert client.get("/api/recommendations", headers=headers_for(staff)).status_code == 403
    assert client.get(f"/api/products/{started['HOT'].id}/decision", headers=headers_for(staff)).status_code == 403
    assert client.post("/api/what-if", json={"product_id": started["HOT"].id, "quantities": [10]},
                       headers=headers_for(staff)).status_code == 403


def test_recalculate_with_another_service_level(client, db, started, manager, headers_for):
    generate(db)
    rec = rec_for(db, started["HOT"], RecommendationType.REORDER)
    h = headers_for(manager)
    lo = client.post(f"/api/recommendations/{rec.id}/recalculate", json={"service_level": 0.8}, headers=h).json()
    hi = client.post(f"/api/recommendations/{rec.id}/recalculate", json={"service_level": 0.99}, headers=h).json()
    assert lo["breakdown"]["safety_stock"] < hi["breakdown"]["safety_stock"]
    assert lo["breakdown"]["order_quantity"] <= hi["breakdown"]["order_quantity"]
    assert "99%" in hi["explanation"]
    # Nothing is saved.
    db.expire_all()
    assert db.get(Recommendation, rec.id).details == rec.details
    assert client.post(f"/api/recommendations/{rec.id}/recalculate", json={"service_level": 1.0},
                       headers=h).status_code == 422
    dead = rec_for(db, started["DEAD"], RecommendationType.DEAD_STOCK)
    r = client.post(f"/api/recommendations/{dead.id}/recalculate", json={"service_level": 0.9}, headers=h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "not_reorder"


def test_dismiss_keeps_the_decision_for_the_day(client, db, started, manager, headers_for):
    generate(db)
    rec = rec_for(db, started["HOT2"], RecommendationType.REORDER)
    h = headers_for(manager)
    r = client.post(f"/api/recommendations/{rec.id}/dismiss", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "DISMISSED"
    assert client.post(f"/api/recommendations/{rec.id}/dismiss", headers=h).status_code == 409
    generate(db)
    assert not [x for x in recs(db, RecommendationType.REORDER) if x.product_id == started["HOT2"].id]
    listed = client.get("/api/recommendations", params={"type": "REORDER", "status": "DISMISSED"}, headers=h).json()
    assert [i["id"] for i in listed["items"]] == [rec.id]


# ---------- purchase orders from recommendations ----------


def test_create_purchase_orders_grouped_by_supplier(client, db, started, manager, headers_for):
    set_stock(db, started["WARM"], 0)
    generate(db)
    hot = rec_for(db, started["HOT"], RecommendationType.REORDER)
    hot2 = rec_for(db, started["HOT2"], RecommendationType.REORDER)
    warm = rec_for(db, started["WARM"], RecommendationType.REORDER)
    r = client.post("/api/recommendations/purchase-orders", headers=headers_for(manager), json={"items": [
        {"recommendation_id": hot.id, "quantity": 77},
        {"recommendation_id": hot2.id},
        {"recommendation_id": warm.id},
    ]})
    assert r.status_code == 201, r.text
    pos = r.json()["purchase_orders"]
    assert len(pos) == 2 and all(p["status"] == "DRAFT" for p in pos)
    by_supplier = {p["supplier"]["name"]: {i["product"]["sku"]: i["quantity"] for i in p["items"]} for p in pos}
    assert by_supplier["Alpha"] == {"HOT": 77, "HOT2": hot2.details["order_quantity"]}
    assert by_supplier["Beta"] == {"WARM": warm.details["order_quantity"]}
    db.expire_all()
    for rec in (hot, hot2, warm):
        rec = db.get(Recommendation, rec.id)
        assert rec.status == RecommendationStatus.ACCEPTED and rec.purchase_order_id is not None
    assert db.get(Recommendation, hot.id).details["accepted_quantity"] == 77


def test_drafts_count_so_the_same_order_is_not_suggested_again(client, db, started, manager, headers_for):
    generate(db)
    hot = rec_for(db, started["HOT"], RecommendationType.REORDER)
    qty = hot.details["order_quantity"]
    client.post("/api/recommendations/purchase-orders", headers=headers_for(manager),
                json={"items": [{"recommendation_id": hot.id}]})
    # The same day: decided today, not offered again.
    generate(db)
    assert not [r for r in recs(db, RecommendationType.REORDER) if r.product_id == started["HOT"].id]
    # Tomorrow: the draft counts in the inventory position.
    advance(client, headers_for(manager), 1)
    later = [r for r in recs(db, RecommendationType.REORDER) if r.product_id == started["HOT"].id]
    if later:
        assert later[0].details["breakdown"]["inputs"]["in_draft"] == qty
        assert later[0].details["order_quantity"] < qty
        assert later[0].details["drafts"]


def test_purchase_orders_split_at_the_line_limit(client, db, started, manager, headers_for, monkeypatch):
    monkeypatch.setattr(decision_service, "MAX_PO_LINES", 1)
    generate(db)
    ids = [rec_for(db, started[s], RecommendationType.REORDER).id for s in ("HOT", "HOT2")]
    r = client.post("/api/recommendations/purchase-orders", headers=headers_for(manager),
                    json={"items": [{"recommendation_id": i} for i in ids]})
    pos = r.json()["purchase_orders"]
    assert len(pos) == 2 and {p["supplier"]["name"] for p in pos} == {"Alpha"}
    assert "part 1 of 2" in pos[0]["notes"] and "part 2 of 2" in pos[1]["notes"]


def test_purchase_orders_are_all_or_nothing(client, db, started, manager, headers_for):
    generate(db)
    hot = rec_for(db, started["HOT"], RecommendationType.REORDER)
    hot2 = rec_for(db, started["HOT2"], RecommendationType.REORDER)
    dead = rec_for(db, started["DEAD"], RecommendationType.DEAD_STOCK)
    h = headers_for(manager)
    client.post(f"/api/recommendations/{hot2.id}/dismiss", headers=h)
    for bad in ([hot.id, hot2.id], [hot.id, dead.id]):
        r = client.post("/api/recommendations/purchase-orders", headers=h,
                        json={"items": [{"recommendation_id": i} for i in bad]})
        assert r.status_code == 409 and r.json()["error"]["code"] == "not_open_reorder"
    r = client.post("/api/recommendations/purchase-orders", headers=h,
                    json={"items": [{"recommendation_id": hot.id}, {"recommendation_id": hot.id}]})
    assert r.status_code == 400
    r = client.post("/api/recommendations/purchase-orders", headers=h, json={"items": [{"recommendation_id": 99999}]})
    assert r.status_code == 404
    db.expire_all()
    assert db.scalar(select(func.count(PurchaseOrder.id))) == 0
    assert db.get(Recommendation, hot.id).status == RecommendationStatus.OPEN


def test_purchase_orders_refused_while_the_clock_runs(client, db, started, manager, headers_for):
    generate(db)
    hot = rec_for(db, started["HOT"], RecommendationType.REORDER)
    db.execute(update(SimulationState).values(is_running=True))
    db.commit()
    r = client.post("/api/recommendations/purchase-orders", headers=headers_for(manager),
                    json={"items": [{"recommendation_id": hot.id}]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "clock_busy"


# ---------- alerts ----------


def test_alert_lifecycle(client, db, started, manager, headers_for):
    generate(db)
    active = alerts(db)
    kinds = {(a.type, a.product_id or a.supplier_id) for a in active}
    assert (AlertType.STOCKOUT_RISK, started["HOT"].id) in kinds
    assert (AlertType.DEAD_STOCK, started["DEAD"].id) in kinds
    assert (AlertType.REORDER_NOW, started["alpha"].id) in kinds
    # One REORDER_NOW per supplier, not per product.
    assert sum(1 for a in active if a.type == AlertType.REORDER_NOW and a.supplier_id == started["alpha"].id) == 1

    generate(db)
    assert {a.id for a in alerts(db)} == {a.id for a in active}  # updated, not duplicated

    h = headers_for(manager)
    assert client.get("/api/alerts/unread-count", headers=h).json()["unread"] == len(active)
    hot_alert = next(a for a in active if a.type == AlertType.STOCKOUT_RISK and a.product_id == started["HOT"].id)
    r = client.post(f"/api/alerts/{hot_alert.id}/read", headers=h)
    assert r.status_code == 200 and r.json()["unread"] == len(active) - 1

    # It gets worse (out of stock): CRITICAL and unread again.
    set_stock(db, started["HOT"], 0)
    generate(db)
    db.expire_all()
    a = db.get(Alert, hot_alert.id)
    assert a.severity.value == "CRITICAL" and a.is_read is False and "out of stock" in a.message

    # Restocked: the alert is resolved, not deleted.
    set_stock(db, started["HOT"], 5000)
    generate(db)
    db.expire_all()
    assert db.get(Alert, hot_alert.id).resolved_on == START
    listed = client.get("/api/alerts", headers=h).json()
    assert hot_alert.id not in {i["id"] for i in listed["items"]}
    resolved = client.get("/api/alerts", params={"active": "false"}, headers=h).json()
    assert hot_alert.id in {i["id"] for i in resolved["items"]}

    assert client.post("/api/alerts/read-all", headers=h).json()["unread"] == 0


def test_sales_staff_see_stockout_alerts_only(client, db, started, staff, headers_for):
    generate(db)
    h = headers_for(staff)
    body = client.get("/api/alerts", headers=h).json()
    assert body["items"] and {i["type"] for i in body["items"]} == {"STOCKOUT_RISK"}
    dead = next(a for a in alerts(db) if a.type == AlertType.DEAD_STOCK)
    assert client.post(f"/api/alerts/{dead.id}/read", headers=h).status_code == 404
    client.post("/api/alerts/read-all", headers=h)
    db.expire_all()
    assert db.get(Alert, dead.id).is_read is False  # staff can't clear what they can't see


def test_overdue_delivery_alert(client, db, started, owner, manager, headers_for):
    hm, ho = headers_for(manager), headers_for(owner)
    r = client.post("/api/purchase-orders", headers=hm, json={
        "supplier_id": started["alpha"].id, "items": [{"product_id": started["HOT"].id, "quantity": 100}]})
    po_id = r.json()["id"]
    client.post(f"/api/purchase-orders/{po_id}/approve", headers=ho)
    ordered = client.post(f"/api/purchase-orders/{po_id}/mark-ordered", headers=hm).json()
    promised = date.fromisoformat(ordered["expected_arrival"])
    assert promised == START + timedelta(days=3)
    # The supplier will be late.
    db.execute(update(PurchaseOrder).where(PurchaseOrder.id == po_id).values(actual_arrival=promised + timedelta(days=4)))
    db.commit()

    # Decisions run after each clock job, so step one day at a time.
    for _ in range(3):
        advance(client, hm, 1)
    assert not [a for a in alerts(db) if a.type == AlertType.OVERDUE_DELIVERY]  # due today: not late yet
    advance(client, hm, 1)
    active = [a for a in alerts(db) if a.type == AlertType.OVERDUE_DELIVERY]
    assert len(active) == 1 and "1 day late" in active[0].message
    for _ in range(3):
        advance(client, hm, 1)  # delivered on promised + 4
    late = [a for a in alerts(db, active=False) if a.type == AlertType.OVERDUE_DELIVERY]
    assert len(late) == 1 and late[0].purchase_order_id == po_id
    assert late[0].created_for_date == promised + timedelta(days=1)
    assert late[0].resolved_on == promised + timedelta(days=4)
    assert "late" in late[0].message


# ---------- the job chain ----------


def test_decisions_chained_after_every_advance(client, db, started, manager, headers_for):
    job = advance(client, headers_for(manager), 1)
    assert job["status"] == "SUCCEEDED"
    c = client.get("/api/simulation/clock", headers=headers_for(manager)).json()
    chain = c["followup_jobs"]
    assert [j["type"] for j in chain] == [decision_service.DECISIONS_JOB]
    assert chain[-1]["status"] == "SUCCEEDED" and c["followup_job"]["id"] == chain[-1]["id"]
    assert c["is_running"] is False
    assert decision_service.status_summary(db)["computed_for"] == START + timedelta(days=1)


def test_refresh_job_and_lock(client, db, started, manager, headers_for):
    h = headers_for(manager)
    r = client.post("/api/recommendations/refresh", headers=h)
    assert r.status_code == 202 and r.json()["status"] == "SUCCEEDED"
    assert r.json()["result"]["computed_for"] == START.isoformat()
    db.execute(update(SimulationState).values(is_running=True))
    db.commit()
    assert client.post("/api/recommendations/refresh", headers=h).status_code == 409


def test_status_is_stale_when_today_moves_without_decisions(client, db, started, manager, headers_for, monkeypatch):
    generate(db)
    monkeypatch.setattr(settings, "DECISIONS_AFTER_CLOCK_JOBS", False)
    advance(client, headers_for(manager), 1)
    s = client.get("/api/recommendations/status", headers=headers_for(manager)).json()
    assert s["computed_for"] == START.isoformat() and s["is_stale"] is True


def test_reset_clears_recommendations_and_alerts(client, db, started, owner, headers_for, monkeypatch):
    generate(db)
    assert recs(db) and alerts(db)
    monkeypatch.setattr(settings, "DECISIONS_AFTER_CLOCK_JOBS", False)
    client.post("/api/simulation/start-date", json={"start_date": START.isoformat(), "confirm": True},
                headers=headers_for(owner))
    db.expire_all()
    assert db.scalar(select(func.count(Recommendation.id))) == 0
    assert db.scalar(select(func.count(Alert.id))) == 0


# ---------- product view and what-if ----------


def test_product_decision(client, db, started, manager, headers_for):
    generate(db)
    r = client.get(f"/api/products/{started['HOT'].id}/decision", headers=headers_for(manager))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["demand_source"] == decisions.DEMAND_MOVING_AVERAGE
    assert body["risk"]["level"] == "HIGH"
    assert body["reorder"]["breakdown"]["order_quantity"] > 0
    assert {x["type"] for x in body["open_recommendations"]} == {"REORDER", "STOCKOUT_RISK"}
    # The live view and the daily run agree.
    stored = rec_for(db, started["HOT"], RecommendationType.REORDER)
    assert body["reorder"]["breakdown"] == stored.details["breakdown"]
    assert client.get("/api/products/999999/decision", headers=headers_for(manager)).status_code == 404


def test_what_if_api(client, db, started, manager, headers_for):
    h = headers_for(manager)
    d = client.get("/api/what-if/defaults", params={"product_id": started["HOT"].id}, headers=h)
    assert d.status_code == 200, d.text
    d = d.json()
    assert d["lead_time_days"] == 3 and d["current_stock"] == 10 and d["unit_cost_is_synthetic"] is True
    assert 0 in d["quantities"] and len(d["quantities"]) <= 4
    assert d["holding_cost_rate"] == pytest.approx(0.2)

    req = {"product_id": started["HOT"].id, "quantities": [0, 100, 200, 400], "period_days": 14}
    a = client.post("/api/what-if", json=req, headers=h)
    assert a.status_code == 200, a.text
    a = a.json()
    assert len(a["options"]) == 5 and a["options"][-1]["is_newsvendor"]
    assert a["samples"] == decisions.N_SAMPLES and a["days"] == 14
    # 10 in stock, about 20 a day and a 3-day lead time: it runs out before any order
    # arrives, whatever the quantity; a bigger order still loses fewer sales.
    assert all(o["stockout_probability"] == 1.0 for o in a["options"][:4])
    assert a["options"][0]["expected_lost_units"] > a["options"][3]["expected_lost_units"]
    with_lead_0 = client.post("/api/what-if", json={**req, "lead_time_days": 0}, headers=h).json()
    assert with_lead_0["options"][3]["stockout_probability"] < with_lead_0["options"][0]["stockout_probability"]
    assert any("synthetic" in s for s in a["assumptions"])
    assert client.post("/api/what-if", json=req, headers=h).json() == a  # seeded: reproducible

    pess = client.post("/api/what-if", json={**req, "scenario": "pessimistic"}, headers=h).json()
    assert pess["demand_total"]["mean"] < a["demand_total"]["mean"]
    own_cost = client.post("/api/what-if", json={**req, "unit_cost": 1.5}, headers=h).json()
    assert own_cost["inputs"]["unit_cost_is_synthetic"] is False

    assert client.post("/api/what-if", json={**req, "quantities": [1, 2, 3, 4, 5]}, headers=h).status_code == 422
    assert client.post("/api/what-if", json={**req, "quantities": [-1]}, headers=h).status_code == 422
    assert client.post("/api/what-if", json={**req, "period_days": 31}, headers=h).status_code == 422
    r = client.post("/api/what-if", json={**req, "scenario": "custom"}, headers=h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_scenario"
    custom = client.post("/api/what-if", json={**req, "scenario": "custom", "custom_pct": 50}, headers=h).json()
    assert custom["inputs"]["demand_multiplier"] == 1.5


# ---------- with forecasts ----------


def test_chain_clock_forecast_decisions(client, db, make_product, history_span, owner, manager, headers_for,
                                        monkeypatch):
    monkeypatch.setattr(forecast_service, "CONFIG", FAST_CONFIG)
    alpha = Supplier(name="Alpha", avg_lead_time_days=3, lead_time_std_days=0, is_synthetic=True)
    db.add(alpha)
    db.commit()
    fast = make_product(sku="FAST", supplier_id=alpha.id, is_forecast_product=True)
    daily, _ = synthetic_daily(date(2010, 6, 1), date(2011, 3, 31), {fast.id: "fast"})
    db.execute(insert(HistoricalSale), [
        {"product_id": fast.id, "invoice_no": f"S{i}", "sold_at": at(r.day.date(), 10),
         "quantity": int(r.units), "unit_price": Decimal("2.00")} for i, r in enumerate(daily.itertuples())])
    calendar_service.rebuild_store_days(db)
    db.commit()

    client.post("/api/simulation/start-date", json={"start_date": START.isoformat(), "confirm": True},
                headers=headers_for(owner))
    c = client.get("/api/simulation/clock", headers=headers_for(manager)).json()
    assert [j["type"] for j in c["followup_jobs"]] == [forecast_service.GENERATE_JOB, decision_service.DECISIONS_JOB]
    assert all(j["status"] == "SUCCEEDED" for j in c["followup_jobs"])

    db.expire_all()
    inputs = decision_inputs.load(db, [fast.id])
    demand = inputs.demand[fast.id]
    assert demand.source == decisions.DEMAND_FORECAST and demand.p10 is not None
    view = decision_service.product_decision(db, fast.id)
    assert view["demand_source"] == decisions.DEMAND_FORECAST
    assert "forecast" in view["reorder"]["explanation"].lower()

    # A forecast set made "tomorrow" (100x the demand) must not be used today.
    current = list(db.scalars(select(Forecast).where(Forecast.product_id == fast.id)))
    db.add_all([Forecast(product_id=f.product_id, model_run_id=f.model_run_id,
                         forecast_date=f.forecast_date + timedelta(days=1), target_date=f.target_date + timedelta(days=1),
                         model_name=f.model_name, p10=f.p10 * 100, p50=f.p50 * 100, p90=f.p90 * 100,
                         is_closed=f.is_closed) for f in current])
    db.commit()
    db.expire_all()
    again = decision_inputs.load(db, [fast.id]).demand[fast.id]
    assert np.array_equal(again.p50, demand.p50) and np.array_equal(again.p90, demand.p90)
    assert decision_service.product_decision(db, fast.id)["reorder"] == view["reorder"]
