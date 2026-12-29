"""Purchase orders: drafts, transitions, roles, seeded lead times, on-order and delivery."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import MovementReason, PurchaseOrder, Role, SimulationState, StockMovement, Supplier
from app.services import purchase_order_service, simulation_service
from tests.conftest import START


@pytest.fixture
def setup(db, make_product, add_history, history_span):
    sup = Supplier(name="Acme", avg_lead_time_days=6, lead_time_std_days=1.5, is_synthetic=True)
    other = Supplier(name="Other", avg_lead_time_days=3, lead_time_std_days=0)
    db.add_all([sup, other])
    db.commit()
    a = make_product(sku="A", supplier_id=sup.id, unit_cost=Decimal("1.20"))
    b = make_product(sku="B", supplier_id=sup.id, unit_cost=Decimal("3.00"))
    c = make_product(sku="C", supplier_id=other.id)
    add_history(a, START - timedelta(days=5), 90)
    simulation_service.set_start_date(db, START)
    return {"sup": sup, "other": other, "a": a, "b": b, "c": c}


@pytest.fixture
def owner(make_user, headers_for):
    return headers_for(make_user(Role.OWNER))


@pytest.fixture
def manager(make_user, headers_for):
    return headers_for(make_user(Role.INVENTORY_MANAGER))


def create(client, headers, setup, items=None, supplier=None):
    items = items or [{"product_id": setup["a"].id, "quantity": 10}, {"product_id": setup["b"].id, "quantity": 2,
                                                                       "unit_cost": "2.75"}]
    return client.post(
        "/api/purchase-orders",
        json={"supplier_id": (supplier or setup["sup"]).id, "items": items, "notes": " weekly order "},
        headers=headers,
    )


def act(client, headers, po_id, action, note=None):
    body = {"note": note} if note else None
    return client.post(f"/api/purchase-orders/{po_id}/{action}", json=body, headers=headers)


def test_create_draft_with_costs_and_totals(client, manager, setup):
    r = create(client, manager, setup)
    assert r.status_code == 201
    po = r.json()
    assert po["status"] == "DRAFT" and po["number"] == f"PO-{po['id']:06d}"
    assert po["notes"] == "weekly order"
    costs = {i["product"]["sku"]: i["unit_cost"] for i in po["items"]}
    assert costs == {"A": "1.20", "B": "2.75"}  # default = product cost; B overridden
    assert po["total_units"] == 12 and Decimal(po["total_cost"]) == Decimal("17.50")
    assert po["allowed_actions"] == ["edit", "approve", "cancel"]
    assert [(e["from_status"], e["to_status"]) for e in po["events"]] == [(None, "DRAFT")]


def test_items_must_belong_to_the_supplier(client, manager, setup):
    r = create(client, manager, setup, items=[{"product_id": setup["c"].id, "quantity": 1}])
    assert r.status_code == 400 and r.json()["error"]["code"] == "product_supplier_mismatch"
    dup = create(client, manager, setup, items=[{"product_id": setup["a"].id, "quantity": 1}] * 2)
    assert dup.json()["error"]["code"] == "duplicate_product"


def test_full_workflow_to_delivery(client, db, owner, manager, setup):
    po = create(client, manager, setup).json()
    approved = act(client, owner, po["id"], "approve").json()
    assert approved["status"] == "APPROVED" and approved["approver"] is not None

    ordered = act(client, manager, po["id"], "mark-ordered").json()
    assert ordered["status"] == "ORDERED"
    # The supplier's promise: its average lead time (6), rounded up.
    assert ordered["lead_time_days"] == 6
    assert ordered["expected_arrival"] == (START + timedelta(days=6)).isoformat()
    assert "actual_arrival" not in ordered  # the real date stays hidden
    row = db.get(PurchaseOrder, po["id"])
    actual = purchase_order_service.draw_lead_time(po["id"], 6, 1.5)  # seeded by id
    assert row.actual_arrival == START + timedelta(days=actual)

    delivered = act(client, manager, po["id"], "mark-delivered").json()
    assert delivered["status"] == "DELIVERED"
    assert [e["to_status"] for e in delivered["events"]] == ["DRAFT", "APPROVED", "ORDERED", "DELIVERED"]
    db.refresh(setup["a"])
    assert setup["a"].current_stock == 14 + 10
    moves = db.scalars(select(StockMovement).where(StockMovement.reason == MovementReason.DELIVERY)).all()
    assert {(m.product_id, m.change, m.reference_id) for m in moves} == {
        (setup["a"].id, 10, po["number"]), (setup["b"].id, 2, po["number"])
    }


def test_replay_delivers_on_the_actual_arrival_day(client, db, owner, manager, setup):
    po = create(client, manager, setup).json()
    act(client, owner, po["id"], "approve")
    act(client, manager, po["id"], "mark-ordered")
    actual = purchase_order_service.draw_lead_time(po["id"], 6, 1.5)
    if actual > 1:
        simulation_service.advance(db, actual - 1)
        assert client.get(f"/api/purchase-orders/{po['id']}", headers=manager).json()["status"] == "ORDERED"
    simulation_service.advance(db, 1)
    after = client.get(f"/api/purchase-orders/{po['id']}", headers=manager).json()
    assert after["status"] == "DELIVERED"
    assert after["delivered_at"][:10] == (START + timedelta(days=actual)).isoformat()
    assert after["events"][-1]["note"] == "Received (simulation)"


def test_late_delivery_arrives_after_the_promise(client, db, owner, manager, setup):
    """With lead time variability, some orders arrive after the promised date."""
    po = create(client, manager, setup).json()
    act(client, owner, po["id"], "approve")
    act(client, manager, po["id"], "mark-ordered")
    row = db.get(PurchaseOrder, po["id"])
    row.actual_arrival = row.expected_arrival + timedelta(days=3)  # a late supplier
    db.commit()
    simulation_service.advance(db, 6)
    assert client.get(f"/api/purchase-orders/{po['id']}", headers=manager).json()["status"] == "ORDERED"
    simulation_service.advance(db, 3)
    assert client.get(f"/api/purchase-orders/{po['id']}", headers=manager).json()["status"] == "DELIVERED"


@pytest.mark.parametrize(
    "path,expected",
    [
        ([], {"approve", "cancel"}),
        (["approve"], {"mark-ordered", "cancel"}),
        (["approve", "mark-ordered"], {"mark-delivered", "cancel"}),
        (["approve", "mark-ordered", "mark-delivered"], set()),
        (["cancel"], set()),
    ],
)
def test_only_allowed_transitions(client, owner, setup, path, expected):
    po = create(client, owner, setup).json()
    for step in path:
        assert act(client, owner, po["id"], step).status_code == 200
    for action in ["approve", "mark-ordered", "mark-delivered", "cancel"]:
        if action in expected:
            continue
        r = act(client, owner, po["id"], action)
        assert r.status_code == 409, action
        assert r.json()["error"]["code"] == "invalid_transition"


@pytest.mark.parametrize(
    "role,create_code,approve_code",
    [(Role.OWNER, 201, 200), (Role.INVENTORY_MANAGER, 201, 403), (Role.SALES_STAFF, 403, 403)],
)
def test_role_matrix(client, make_user, headers_for, owner, setup, role, create_code, approve_code):
    h = headers_for(make_user(role))
    assert create(client, h, setup).status_code == create_code
    po = create(client, owner, setup).json()
    assert act(client, h, po["id"], "approve").status_code == approve_code
    assert client.get("/api/purchase-orders", headers=h).status_code == (403 if role == Role.SALES_STAFF else 200)


def test_only_drafts_can_be_edited(client, owner, manager, setup):
    po = create(client, manager, setup).json()
    edit = {"supplier_id": setup["sup"].id, "items": [{"product_id": setup["b"].id, "quantity": 7}]}
    r = client.put(f"/api/purchase-orders/{po['id']}", json=edit, headers=manager)
    assert r.status_code == 200
    assert [(i["product"]["sku"], i["quantity"]) for i in r.json()["items"]] == [("B", 7)]

    act(client, owner, po["id"], "approve")
    r = client.put(f"/api/purchase-orders/{po['id']}", json=edit, headers=manager)
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_editable"


def test_on_order_counts_approved_and_ordered_only(client, owner, manager, setup):
    a = setup["a"]
    draft = create(client, manager, setup, items=[{"product_id": a.id, "quantity": 1}]).json()
    approved = create(client, manager, setup, items=[{"product_id": a.id, "quantity": 10}]).json()
    ordered = create(client, manager, setup, items=[{"product_id": a.id, "quantity": 100}]).json()
    cancelled = create(client, manager, setup, items=[{"product_id": a.id, "quantity": 1000}]).json()
    act(client, owner, approved["id"], "approve")
    act(client, owner, ordered["id"], "approve")
    act(client, manager, ordered["id"], "mark-ordered")
    act(client, owner, cancelled["id"], "approve")
    act(client, manager, cancelled["id"], "cancel")
    assert draft["status"] == "DRAFT"

    product = client.get(f"/api/products/{a.id}", headers=manager).json()
    assert product["on_order"] == 110
    listed = client.get("/api/products", params={"search": "A", "status": "all"}, headers=manager).json()
    assert {p["sku"]: p["on_order"] for p in listed["items"]}["A"] == 110


def test_lead_time_is_reproducible_and_at_least_one_day():
    assert purchase_order_service.draw_lead_time(7, 5, 2) == purchase_order_service.draw_lead_time(7, 5, 2)
    assert all(purchase_order_service.draw_lead_time(i, 1, 5) >= 1 for i in range(1, 200))
    assert purchase_order_service.draw_lead_time(3, 4, 0) == 4


def test_status_changes_blocked_while_clock_runs(client, db, owner, setup):
    po = create(client, owner, setup).json()
    db.get(SimulationState, 1).is_running = True
    db.commit()
    r = act(client, owner, po["id"], "approve")
    assert r.status_code == 409 and r.json()["error"]["code"] == "clock_busy"


def test_list_filters(client, owner, setup):
    create(client, owner, setup)
    po = create(client, owner, setup).json()
    act(client, owner, po["id"], "cancel")
    all_ = client.get("/api/purchase-orders", headers=owner).json()
    assert all_["total"] == 2
    cancelled = client.get("/api/purchase-orders", params={"status": "CANCELLED"}, headers=owner).json()
    assert [p["id"] for p in cancelled["items"]] == [po["id"]]
    other = client.get("/api/purchase-orders", params={"supplier_id": setup["other"].id}, headers=owner).json()
    assert other["total"] == 0
