import pytest

from app.models import Category, Role, Supplier


@pytest.fixture
def manager_headers(make_user, headers_for):
    make_user(Role.OWNER)
    return headers_for(make_user(Role.INVENTORY_MANAGER))


@pytest.fixture
def refs(db):
    cat = Category(name="Kitchen")
    sup = Supplier(name="Acme", avg_lead_time_days=5, lead_time_std_days=1.5, is_synthetic=True)
    db.add_all([cat, sup])
    db.commit()
    return cat, sup


def create(client, headers, **overrides):
    body = {"sku": "MUG-1", "name": "Mug", "unit_price": "4.95", "unit_cost": "2.10"} | overrides
    return client.post("/api/products", json=body, headers=headers)


def test_create_product_with_initial_stock_records_initial_movement(client, manager_headers, refs):
    cat, sup = refs
    resp = create(client, manager_headers, category_id=cat.id, supplier_id=sup.id, initial_stock=12)
    assert resp.status_code == 201, resp.text
    p = resp.json()
    assert p["current_stock"] == 12
    assert p["unit_price"] == "4.95" and p["currency"] == "GBP"
    assert p["category"]["name"] == "Kitchen"
    assert p["supplier"] == {"id": sup.id, "name": "Acme", "is_synthetic": True}
    assert (p["service_level"], p["review_period_days"]) == (0.95, 7)

    moves = client.get(f"/api/products/{p['id']}/movements", headers=manager_headers).json()
    assert moves["total"] == 1
    assert moves["items"][0]["reason"] == "INITIAL"
    assert moves["items"][0]["balance_after"] == 12


def test_stock_cannot_be_set_directly(client, manager_headers):
    assert create(client, manager_headers, current_stock=50).status_code == 422
    pid = create(client, manager_headers).json()["id"]
    resp = client.patch(f"/api/products/{pid}", json={"current_stock": 50}, headers=manager_headers)
    assert resp.status_code == 422


def test_duplicate_sku_is_rejected(client, manager_headers):
    create(client, manager_headers, sku="ABC")
    resp = create(client, manager_headers, sku="abc")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "sku_taken"


def test_money_must_have_at_most_two_decimals(client, manager_headers):
    assert create(client, manager_headers, unit_price="1.999").status_code == 422


def test_unknown_supplier_is_rejected(client, manager_headers):
    resp = create(client, manager_headers, supplier_id=999)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "supplier_not_found"


def test_adjustment_flow(client, manager_headers):
    pid = create(client, manager_headers, initial_stock=5).json()["id"]

    missing_note = client.post(f"/api/products/{pid}/adjustments", json={"change": -1}, headers=manager_headers)
    assert missing_note.status_code == 422

    too_much = client.post(
        f"/api/products/{pid}/adjustments", json={"change": -6, "note": "Broken"}, headers=manager_headers
    )
    assert too_much.status_code == 409
    assert too_much.json()["error"]["code"] == "insufficient_stock"

    ok = client.post(
        f"/api/products/{pid}/adjustments", json={"change": -2, "note": "Two broken in storage"}, headers=manager_headers
    )
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["product"]["current_stock"] == 3
    assert body["movement"]["reason"] == "ADJUSTMENT"
    assert body["movement"]["note"] == "Two broken in storage"
    assert body["movement"]["user"]["name"].startswith("Inventory_Manager")

    history = client.get(f"/api/products/{pid}/movements", headers=manager_headers).json()
    assert [m["reason"] for m in history["items"]] == ["ADJUSTMENT", "INITIAL"]


def test_list_search_filter_sort_paginate(client, manager_headers, refs):
    cat, sup = refs
    create(client, manager_headers, sku="A-1", name="Red Mug", category_id=cat.id, initial_stock=3)
    create(client, manager_headers, sku="A-2", name="Blue Mug", supplier_id=sup.id, initial_stock=9)
    pid = create(client, manager_headers, sku="B-1", name="Tea Towel", initial_stock=1).json()["id"]
    client.post(f"/api/products/{pid}/deactivate", headers=manager_headers)

    def names(**params):
        r = client.get("/api/products", params=params, headers=manager_headers)
        assert r.status_code == 200, r.text
        return [p["name"] for p in r.json()["items"]]

    assert names() == ["Blue Mug", "Red Mug"]  # active only, sorted by name
    assert names(status="all") == ["Blue Mug", "Red Mug", "Tea Towel"]
    assert names(status="inactive") == ["Tea Towel"]
    assert names(search="mug", sort="-current_stock") == ["Blue Mug", "Red Mug"]
    assert names(search="a-1") == ["Red Mug"]
    assert names(category_id=cat.id) == ["Red Mug"]
    assert names(supplier_id=sup.id) == ["Blue Mug"]
    assert names(search="%") == []  # wildcards are treated literally

    page = client.get("/api/products", params={"status": "all", "page_size": 2, "page": 2}, headers=manager_headers).json()
    assert page["total"] == 3 and page["page"] == 2 and [p["name"] for p in page["items"]] == ["Tea Towel"]

    bad = client.get("/api/products", params={"sort": "password"}, headers=manager_headers)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_sort"


def test_deactivate_and_reactivate(client, manager_headers):
    pid = create(client, manager_headers).json()["id"]
    assert client.post(f"/api/products/{pid}/deactivate", headers=manager_headers).json()["is_active"] is False
    assert client.post(f"/api/products/{pid}/activate", headers=manager_headers).json()["is_active"] is True


def test_supplier_in_use_cannot_be_deleted(client, manager_headers, refs):
    _, sup = refs
    create(client, manager_headers, supplier_id=sup.id)
    resp = client.delete(f"/api/suppliers/{sup.id}", headers=manager_headers)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "supplier_in_use"

    listed = client.get("/api/suppliers", headers=manager_headers).json()
    assert listed["items"][0]["product_count"] == 1


def test_supplier_crud(client, manager_headers):
    created = client.post(
        "/api/suppliers",
        json={"name": "Bolt Ltd", "email": "", "avg_lead_time_days": 10, "lead_time_std_days": 2, "is_synthetic": True},
        headers=manager_headers,
    )
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    assert created.json()["email"] is None

    updated = client.patch(f"/api/suppliers/{sid}", json={"avg_lead_time_days": 12}, headers=manager_headers)
    assert updated.json()["avg_lead_time_days"] == 12

    assert client.delete(f"/api/suppliers/{sid}", headers=manager_headers).status_code == 204
    assert client.get(f"/api/suppliers/{sid}", headers=manager_headers).status_code == 404


def test_unknown_route_and_missing_product_use_error_format(client, manager_headers):
    r = client.get("/api/products/12345", headers=manager_headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    r = client.get("/api/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["database"] == "ok"
