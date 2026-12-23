"""Manual sales, the sales list, lost sales access, settings and the cleaning report."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import DataImportRun, Role, Sale, SaleSource, SimulationState, StockMovement
from app.services import simulation_service
from tests.conftest import START


@pytest.fixture
def shop(db, make_product, add_history, history_span):
    a = make_product(sku="A", unit_price=Decimal("2.50"))
    b = make_product(sku="B", unit_price=Decimal("4.00"))
    add_history(a, START - timedelta(days=5), 90)  # starting stock 14
    add_history(b, START - timedelta(days=5), 30)  # starting stock 5
    simulation_service.set_start_date(db, START)
    return a, b


def sell(client, headers, lines):
    return client.post("/api/sales", json={"lines": lines}, headers=headers)


def test_manual_sale_reduces_stock_and_is_listed(client, db, make_user, headers_for, shop):
    a, b = shop
    h = headers_for(make_user(Role.SALES_STAFF))
    r = sell(client, h, [{"product_id": a.id, "quantity": 3}, {"product_id": b.id, "quantity": 2}])
    assert r.status_code == 201
    body = r.json()
    assert body["invoice_no"].startswith("MAN-")
    assert body["total_units"] == 5
    assert Decimal(body["total_revenue"]) == Decimal("15.50")  # 3 x 2.50 + 2 x 4.00
    assert body["sold_at"][:10] == START.isoformat()  # simulated today, not the wall clock

    db.refresh(a)
    db.refresh(b)
    assert (a.current_stock, b.current_stock) == (11, 3)
    listed = client.get("/api/sales", params={"source": "MANUAL"}, headers=h).json()
    assert listed["total"] == 2
    assert listed["totals"]["units"] == 5


def test_insufficient_stock_rejects_the_whole_sale(client, db, make_user, headers_for, shop):
    a, b = shop
    before = db.scalar(select(func.count()).select_from(StockMovement))
    r = sell(client, headers_for(make_user(Role.SALES_STAFF)),
             [{"product_id": a.id, "quantity": 1}, {"product_id": b.id, "quantity": 6}])
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "insufficient_stock"
    db.refresh(a)
    assert a.current_stock == 14  # the first line was not applied either
    assert db.scalar(select(func.count()).select_from(StockMovement)) == before
    assert db.scalar(select(func.count()).select_from(Sale).where(Sale.source == SaleSource.MANUAL)) == 0


def test_sale_validation(client, db, make_user, headers_for, shop):
    a, _ = shop
    h = headers_for(make_user(Role.SALES_STAFF))
    assert sell(client, h, []).status_code == 422
    assert sell(client, h, [{"product_id": a.id, "quantity": 0}]).status_code == 422
    dup = sell(client, h, [{"product_id": a.id, "quantity": 1}, {"product_id": a.id, "quantity": 1}])
    assert dup.json()["error"]["code"] == "duplicate_product"
    assert sell(client, h, [{"product_id": 999999, "quantity": 1}]).status_code == 404
    a.is_active = False
    db.commit()
    assert sell(client, h, [{"product_id": a.id, "quantity": 1}]).json()["error"]["code"] == "product_inactive"


def test_sales_blocked_while_clock_runs(client, db, make_user, headers_for, shop):
    a, _ = shop
    db.get(SimulationState, 1).is_running = True
    db.commit()
    r = sell(client, headers_for(make_user(Role.OWNER)), [{"product_id": a.id, "quantity": 1}])
    assert r.status_code == 409 and r.json()["error"]["code"] == "clock_busy"


def test_sales_list_filters_and_totals(client, make_user, headers_for, shop):
    a, b = shop
    h = headers_for(make_user(Role.SALES_STAFF))
    imported = client.get("/api/sales", params={"source": "IMPORTED"}, headers=h).json()
    assert imported["total"] == 3  # the two products' history lines + the anchor's first line
    only_a = client.get("/api/sales", params={"product_id": a.id}, headers=h).json()
    assert only_a["totals"]["units"] == 90
    assert only_a["totals"]["currency"] == "GBP"
    window = client.get(
        "/api/sales",
        params={"date_from": (START - timedelta(days=5)).isoformat(), "date_to": (START - timedelta(days=5)).isoformat()},
        headers=h,
    ).json()
    assert window["totals"]["units"] == 120
    bad = client.get("/api/sales", params={"date_from": "2011-02-01", "date_to": "2011-01-01"}, headers=h)
    assert bad.json()["error"]["code"] == "invalid_date_range"


@pytest.mark.parametrize("role,expected", [(Role.OWNER, 200), (Role.INVENTORY_MANAGER, 200), (Role.SALES_STAFF, 403)])
def test_lost_sales_for_managers_only(client, make_user, headers_for, shop, role, expected):
    assert client.get("/api/lost-sales", headers=headers_for(make_user(role))).status_code == expected


def test_products_show_on_order_zero_by_default(client, make_user, headers_for, shop):
    a, _ = shop
    r = client.get(f"/api/products/{a.id}", headers=headers_for(make_user(Role.SALES_STAFF)))
    assert r.json()["on_order"] == 0


def test_settings_and_cleaning_report(client, db, make_user, headers_for):
    h = headers_for(make_user(Role.INVENTORY_MANAGER))
    s = client.get("/api/settings", headers=h).json()
    assert s["holding_cost_is_synthetic"] is True and s["currency"] == "GBP"
    assert client.get("/api/data/cleaning-report", headers=h).json()["error"]["code"] == "no_report"

    db.add(DataImportRun(kind="dataset_seed", source_file="x.xlsx",
                         report={"cleaning": {"raw_rows": 10}, "synthetic": {"seed": 42}, "seed": {"products": 1}}))
    db.commit()
    report = client.get("/api/data/cleaning-report", headers=h).json()
    assert report["cleaning"]["raw_rows"] == 10 and report["synthetic"]["seed"] == 42
    assert client.get("/api/settings", headers=headers_for(make_user(Role.SALES_STAFF))).status_code == 403
