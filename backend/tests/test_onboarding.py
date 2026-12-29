"""Onboarding imports (live mode part 2) through the API: suppliers, products and
sales history, unknown SKUs, wide files, all-or-nothing writes, the readiness
check, "Evaluate on my data", the wizard status and the role checks.

Wall-clock time is frozen (clock_service.wall_now) at 01:30 on 11 March 2026 in
India, as in test_live_mode.
"""

import io
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select

from app.data.onboarding import templates
from app.models import Product, Role, Supplier, User
from app.models.analytics import StoreDay
from app.models.category import Category
from app.models.enums import MovementReason, SaleSource
from app.models.onboarding import OnboardingUpload
from app.models.sale import Sale
from app.models.simulation_state import SimulationState
from app.models.stock_movement import StockMovement
from app.schemas.workspace import BusinessSettings
from app.services import backtest_service, calendar_service, clock_service, inventory_service, workspace_service
from tests.conftest import START

IST = ZoneInfo("Asia/Kolkata")
FIXED = datetime(2026, 3, 10, 20, 0, tzinfo=timezone.utc)  # 01:30 on 11 March in India
TODAY = date(2026, 3, 11)


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(clock_service, "wall_now", lambda zone: FIXED.astimezone(zone))


@pytest.fixture
def owner(make_user) -> User:
    return make_user(Role.OWNER, email="boss@shop.example")


@pytest.fixture
def manager(make_user) -> User:
    return make_user(Role.INVENTORY_MANAGER, email="manager@shop.example")


@pytest.fixture
def sim_clock(db):
    db.add(SimulationState(id=1, sim_date=START, start_date=START))
    db.commit()


@pytest.fixture
def live(db, owner, frozen, sim_clock):
    workspace_service.start_live_setup(db, owner, "LIVE", BusinessSettings())
    return db


@pytest.fixture
def h(manager, headers_for):
    return headers_for(manager)


def post(client, kind, step, content, h, options=None, filename="file.csv"):
    data = {"options": json.dumps(options)} if options is not None else {}
    body = content.encode("utf-8") if isinstance(content, str) else content
    return client.post(f"/api/onboarding/{kind}/{step}", files={"file": (filename, body, "text/csv")},
                       data=data, headers=h)


def ok(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


def count(db, model) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model)) or 0


def add_product(db, sku, *, price="100.00", stock=0, active=True) -> Product:
    p = Product(sku=sku, name=f"Product {sku}", unit_price=Decimal(price), unit_cost=Decimal("60.00"),
                current_stock=0, is_active=active)
    db.add(p)
    db.flush()
    if stock:
        inventory_service.apply_stock_change(db, product_id=p.id, change=stock, reason=MovementReason.INITIAL)
    db.commit()
    return p


def add_sales(db, product, first: date, last: date, qty=2):
    d = first
    while d <= last:
        db.add(Sale(product_id=product.id, quantity=qty, unit_price=Decimal("10.00"), invoice_no=f"I-{d}-{product.id}",
                    sold_at=datetime(d.year, d.month, d.day, 11, tzinfo=IST), source=SaleSource.IMPORTED))
        d += timedelta(days=1)
    db.commit()


# ---------- mode and roles ----------


def test_imports_need_live_mode(client, owner, headers_for, sim_clock):
    r = post(client, "suppliers", "inspect", "name,lead time\nA,5\n", headers_for(owner))
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_live"


def test_imports_are_for_managers_and_evaluate_for_the_owner(client, live, make_user, headers_for, manager):
    staff = headers_for(make_user(Role.SALES_STAFF))
    assert post(client, "suppliers", "preview", "name,lead time\nA,5\n", staff).status_code == 403
    assert client.get("/api/onboarding/status", headers=staff).status_code == 403
    assert client.post("/api/onboarding/evaluate", json={}, headers=headers_for(manager)).status_code == 403
    assert post(client, "suppliers", "inspect", "name,lead time\nA,5\n", headers_for(manager)).status_code == 200


# ---------- suppliers ----------


def test_supplier_import_previews_then_writes(client, live, h, db):
    db.add(Supplier(name="Old Supplier", avg_lead_time_days=4, lead_time_std_days=1))
    db.commit()
    csv = ("Vendor Name,Delivery Days,Contact Person,Email ID,Mobile\n"
           "Sharma Traders,5,Ravi,orders@sharma.example,+91 98765 43210\n"
           "old supplier,9,,,\n"
           "Green Valley,abc,,,\n"
           "Sharma Traders,6,,,\n"
           "Blue Hills,2,,not-an-email,\n")
    info = ok(post(client, "suppliers", "inspect", csv, h))
    assert info["suggested_mapping"]["name"] == "Vendor Name"
    assert info["suggested_mapping"]["avg_lead_time_days"] == "Delivery Days"
    assert info["rows"] == 5 and info["sample"][0]["Vendor Name"] == "Sharma Traders"

    p = ok(post(client, "suppliers", "preview", csv, h))
    assert p["can_confirm"] and count(db, Supplier) == 1  # preview writes nothing
    assert p["totals"]["to_import"] == 2
    assert p["counts"]["skipped"] == {"exists": 1}
    assert p["counts"]["errors"] == {"invalid_number": 1, "duplicate_in_file": 1}
    assert p["counts"]["warnings"] == {"invalid_email": 1}
    assert {(e["row"], e["column"]) for e in p["errors"]} == {(4, "Delivery Days"), (5, "Vendor Name")}

    result = ok(post(client, "suppliers", "confirm", csv, h), 201)
    assert result["imported"] == 2
    db.expire_all()
    sharma = db.scalar(select(Supplier).where(Supplier.name == "Sharma Traders"))
    assert sharma.avg_lead_time_days == 5 and sharma.lead_time_std_days == pytest.approx(1.0)  # 20% default
    assert sharma.is_synthetic is False and sharma.phone == "+91 98765 43210"
    blue = db.scalar(select(Supplier).where(Supplier.name == "Blue Hills"))
    assert blue.email is None  # invalid email left out, with a warning
    assert db.scalar(select(Supplier.avg_lead_time_days).where(Supplier.name == "Old Supplier")) == 4  # kept


def test_missing_required_columns_block_the_import(client, live, h, db):
    csv = "Vendor,Phone\nSharma,123\n"
    p = ok(post(client, "suppliers", "preview", csv, h))
    assert not p["can_confirm"]
    assert p["blocking"][0]["code"] == "missing_columns"
    assert p["blocking"][0]["details"]["missing"] == ["avg_lead_time_days"]
    r = post(client, "suppliers", "confirm", csv, h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "missing_columns"
    assert count(db, Supplier) == 0
    # The user can map a column themselves; extra columns are ignored.
    p = ok(post(client, "suppliers", "preview", csv, h, {"mapping": {"name": "Vendor", "avg_lead_time_days": "Phone"}}))
    assert p["can_confirm"] and p["ignored_columns"] == []


def test_a_mapping_that_uses_a_column_twice_is_refused(client, live, h):
    p = ok(post(client, "suppliers", "preview", "A,B\nx,1\n", h, {"mapping": {"name": "A", "avg_lead_time_days": "A"}}))
    assert p["blocking"][0]["code"] == "invalid_mapping" and not p["can_confirm"]


# ---------- products ----------


PRODUCTS = ("Item Code,Item Name,Rate,Closing Stock,Cost Price,Group,Vendor\n"
            "RICE-5KG,Basmati rice 5 kg,\"₹650\",40,520,Groceries,Sharma Traders\n"
            "TEA,Assam tea,\"1,250.00\",12,,Beverages,Unknown Co\n"
            "OLD-1,Old product,10,99,5,,\n"
            "BAD-1,Bad stock,10,-3,5,,\n"
            "DAL,Toor dal,160,0,128,groceries,sharma traders\n")


def test_product_import_records_opening_stock_and_estimates_missing_costs(client, live, h, db):
    db.add(Supplier(name="Sharma Traders", avg_lead_time_days=5, lead_time_std_days=1))
    db.add(Category(name="Groceries"))
    db.commit()
    old = add_product(db, "old-1", stock=7)

    p = ok(post(client, "products", "preview", PRODUCTS, h))
    assert p["mapping"]["current_stock"] == "Closing Stock" and p["mapping"]["supplier"] == "Vendor"
    assert p["totals"]["to_import"] == 3
    assert p["counts"]["skipped"] == {"exists": 1} and p["counts"]["errors"] == {"out_of_range": 1}
    assert p["counts"]["warnings"] == {"cost_estimated": 1}  # TEA: also an unknown supplier, one warning shown
    assert p["totals"]["new_categories"] == ["Beverages"] and p["totals"]["stock_units"] == 52
    assert count(db, Product) == 1

    ok(post(client, "products", "confirm", PRODUCTS, h), 201)
    db.expire_all()
    rice = db.scalar(select(Product).where(Product.sku == "RICE-5KG"))
    tea = db.scalar(select(Product).where(Product.sku == "TEA"))
    dal = db.scalar(select(Product).where(Product.sku == "DAL"))
    assert rice.unit_price == Decimal("650.00") and rice.current_stock == 40 and not rice.is_synthetic_cost
    assert rice.supplier_id is not None and dal.supplier_id == rice.supplier_id  # names match ignoring case
    assert tea.unit_cost == Decimal("750.00") and tea.is_synthetic_cost and tea.supplier_id is None
    assert dal.current_stock == 0 and rice.category_id == dal.category_id
    assert count(db, Category) == 2
    moves = db.scalars(select(StockMovement).where(StockMovement.product_id.in_([rice.id, tea.id, dal.id]))).all()
    assert sorted((m.product_id, m.change, m.reason) for m in moves) == sorted(
        [(rice.id, 40, MovementReason.INITIAL), (tea.id, 12, MovementReason.INITIAL)])  # no movement for 0
    assert db.get(Product, old.id).current_stock == 7  # an existing SKU is not touched


def test_a_failed_product_import_writes_nothing(client, live, h, db, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(inventory_service, "apply_stock_changes", broken)
    with pytest.raises(RuntimeError):
        post(client, "products", "confirm", PRODUCTS, h)
    assert count(db, Product) == 0 and count(db, Category) == 0 and count(db, StockMovement) == 0


def test_excel_and_csv_give_the_same_preview(client, live, h):
    book = Workbook()
    for line in PRODUCTS.strip().split("\n"):
        import csv as csvmod

        book.active.append(next(csvmod.reader([line])))
    buf = io.BytesIO()
    book.save(buf)
    from_xlsx = ok(post(client, "products", "preview", buf.getvalue(), h, filename="stock.xlsx"))
    from_csv = ok(post(client, "products", "preview", PRODUCTS, h))
    assert from_xlsx["file_type"] == "xlsx" and from_csv["file_type"] == "csv"
    for key in ("rows", "totals", "counts", "errors", "warnings", "mapping"):
        assert from_xlsx[key] == from_csv[key], key


# ---------- sales history ----------


def test_ambiguous_dates_block_until_the_user_chooses(client, live, h, db):
    add_product(db, "RICE")
    csv = "Bill Date,Item Code,Qty,Rate,Bill No\n03/04/2025,RICE,2,650,B1\n05/06/2025,RICE,1,650,B2\n"
    p = ok(post(client, "sales", "preview", csv, h))
    assert not p["can_confirm"] and p["blocking"][0]["code"] == "ambiguous_dates"
    assert {c["key"] for c in p["date"]["candidates"]} == {"DD/MM/YYYY", "MM/DD/YYYY"}
    r = post(client, "sales", "confirm", csv, h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "ambiguous_dates"
    p = ok(post(client, "sales", "preview", csv, h, {"date_format": "DD/MM/YYYY"}))
    assert p["can_confirm"] and p["date"]["status"] == "chosen"
    assert p["totals"]["first_day"] == "2025-04-03" and p["totals"]["last_day"] == "2025-06-05"
    p = ok(post(client, "sales", "preview", csv, h, {"date_format": "MM/DD/YYYY"}))
    assert p["totals"]["first_day"] == "2025-03-04"


def test_sales_history_is_imported_by_a_job_without_changing_stock(client, live, h, db):
    rice = add_product(db, "RICE", stock=5)
    tea = add_product(db, "TEA")
    csv = ("Date,SKU,Qty,Price,Invoice No\n"
           "2025-04-01,RICE,2,650,B1\n"
           "2025-04-01,TEA,1,\"₹1,250\",B1\n"
           "2025-04-02 18:45,rice,1,640,B2\n"
           "2025-04-02,RICE,-1,640,B3\n"       # a return: skipped
           "2025-04-02,RICE,1,0,B4\n"          # price below 0.01: error
           "2026-03-12,RICE,1,650,B5\n"        # tomorrow in India: error
           "2026-03-11,RICE,1,650,B6\n"        # today without a time: allowed (placed at now)
           "2025-04-01,RICE,2,650,B1\n")       # exact duplicate line: skipped
    p = ok(post(client, "sales", "preview", csv, h))
    assert p["totals"]["to_import"] == 4 and p["totals"]["units"] == 5
    assert p["counts"]["skipped"] == {"non_positive_quantity": 1, "duplicate_line": 1}
    assert p["counts"]["errors"] == {"invalid_price": 1, "future_date": 1}
    started = ok(post(client, "sales", "confirm", csv, h), 202)
    assert started["job"]["status"] == "SUCCEEDED", started["job"]
    db.expire_all()
    sales = db.scalars(select(Sale).order_by(Sale.sold_at)).all()
    assert [(s.product_id, s.quantity, s.invoice_no, s.source) for s in sales] == [
        (rice.id, 2, "B1", SaleSource.IMPORTED), (tea.id, 1, "B1", SaleSource.IMPORTED),
        (rice.id, 1, "B2", SaleSource.IMPORTED), (rice.id, 1, "B6", SaleSource.IMPORTED)]
    assert sales[0].sold_at == datetime(2025, 4, 1, 12, tzinfo=IST)  # a date alone: midday, business time
    assert sales[2].sold_at == datetime(2025, 4, 2, 18, 45, tzinfo=IST)
    assert sales[3].sold_at == FIXED
    assert tea.id and sales[1].unit_price == Decimal("1250.00")
    assert db.get(Product, rice.id).current_stock == 5  # history doesn't change stock
    assert count(db, StockMovement) == 1  # only the opening stock
    assert db.scalar(select(func.min(StoreDay.day))) == date(2025, 4, 1)  # calendar rebuilt from history
    upload = db.get(OnboardingUpload, started["upload_id"])
    assert upload.status == "IMPORTED" and upload.content is None and upload.report["imported"] == 4

    # The same file again: every line is already there.
    again = ok(post(client, "sales", "preview", csv, h))
    assert again["counts"]["skipped"]["already_imported"] == 4 and not again["can_confirm"]


def test_unknown_skus_are_skipped_or_created(client, live, h, db):
    add_product(db, "RICE")
    csv = ("Date,SKU,Qty,Price,Item Name\n2025-04-01,RICE,1,650,Rice\n2025-04-01,NEW-1,2,90,New thing\n"
           "2025-04-02,NEW-1,1,110,New thing\n")
    p = ok(post(client, "sales", "preview", csv, h))
    t = p["totals"]
    assert t["unknown_skus"] == 1 and t["unknown_sku_rows"] == 2
    assert t["rows_if_skipping_unknown"] == 1 and t["rows_if_creating_unknown"] == 3
    assert t["to_import"] == 1 and p["counts"]["skipped"] == {"unknown_sku": 2}
    p = ok(post(client, "sales", "preview", csv, h, {"unknown_skus": "create"}))
    assert p["totals"]["to_import"] == 3 and p["counts"]["warnings"] == {"creates_product": 2}
    assert count(db, Product) == 1
    ok(post(client, "sales", "confirm", csv, h, {"unknown_skus": "create"}), 202)
    db.expire_all()
    new = db.scalar(select(Product).where(Product.sku == "NEW-1"))
    assert new.name == "New thing" and new.unit_price == Decimal("100.00") and new.current_stock == 0
    assert new.is_synthetic_cost and new.unit_cost == Decimal("60.00")
    assert db.scalar(select(func.sum(Sale.quantity)).where(Sale.product_id == new.id)) == 3


def test_wide_sales_files_are_reshaped(client, live, h, db):
    rice = add_product(db, "RICE", price="650.00")
    csv = "Item Code,Item Name,13-04-2025,14-04-2025,15-04-2025\nRICE,Rice,3,,2\nNOPE,Nope,1,1,1\n"
    info = ok(post(client, "sales", "inspect", csv, h))
    assert info["suggested_layout"] == "wide" and info["wide_suggested_mapping"]["sku"] == "Item Code"
    p = ok(post(client, "sales", "preview", csv, h, {"layout": "wide"}))
    assert p["date"]["source"] == "headers" and p["date"]["format"] == "DD-MM-YYYY"
    assert p["totals"]["to_import"] == 2 and p["totals"]["units"] == 5
    assert p["counts"]["skipped"] == {"unknown_sku": 3}
    assert any(n["code"] == "wide_layout" for n in p["notices"])
    ok(post(client, "sales", "confirm", csv, h, {"layout": "wide"}), 202)
    db.expire_all()
    sales = db.scalars(select(Sale).order_by(Sale.sold_at)).all()
    assert [(s.product_id, s.quantity, s.invoice_no, s.unit_price) for s in sales] == [
        (rice.id, 3, None, Decimal("650.00")), (rice.id, 2, None, Decimal("650.00"))]  # the product's price
    assert sales[0].sold_at == datetime(2025, 4, 13, 12, tzinfo=IST)
    # Headers that fit two formats (01-04 / 02-04) need a choice, as dates in cells do.
    p = ok(post(client, "sales", "preview", "SKU,01-04-2025,02-04-2025\nRICE,1,1\n", h, {"layout": "wide"}))
    assert p["blocking"][0]["code"] == "ambiguous_dates"


def test_a_failed_sales_job_writes_nothing_and_drops_the_file(client, live, h, db, monkeypatch):
    add_product(db, "RICE")

    def broken(*args, **kwargs):
        raise RuntimeError("calendar broke")

    monkeypatch.setattr(calendar_service, "rebuild_store_days", broken)
    started = ok(post(client, "sales", "confirm", "Date,SKU,Qty,Price\n2025-04-01,RICE,1,650\n", h, ), 202)
    assert started["job"]["status"] == "FAILED"
    assert count(db, Sale) == 0
    upload = db.get(OnboardingUpload, started["upload_id"])
    db.refresh(upload)
    assert upload.status == "FAILED" and upload.content is None and "calendar broke" in upload.report["error"]


def test_dataset_rules_are_off_unless_chosen(client, live, h, db):
    add_product(db, "POST")
    csv = "Date,SKU,Qty,Price,Invoice\n2025-04-01,POST,1,5,C123\n"
    assert ok(post(client, "sales", "preview", csv, h))["totals"]["to_import"] == 1
    p = ok(post(client, "sales", "preview", csv, h, {"apply_dataset_rules": True}))
    assert p["totals"]["to_import"] == 0 and p["counts"]["skipped"] == {"cancelled_invoice": 1}


# ---------- templates, readiness, evaluation, status ----------


def test_the_three_templates_import_in_order(client, live, h, db):
    items = ok(client.get("/api/onboarding/templates", headers=h))["items"]
    by_name = {t["name"]: t for t in items}
    assert set(by_name) == set(templates.TEMPLATES)
    assert ok(post(client, "suppliers", "confirm", by_name["suppliers"]["content"], h), 201)["imported"] == 2
    assert ok(post(client, "products", "confirm", by_name["products"]["content"], h), 201)["imported"] == 3
    started = ok(post(client, "sales", "confirm", by_name["sales"]["content"], h), 202)
    assert started["job"]["result"]["imported"] == 4
    wide_started = ok(post(client, "sales", "confirm", by_name["sales_wide"]["content"], h, {"layout": "wide"}), 202)
    assert wide_started["job"]["status"] == "SUCCEEDED"


def test_readiness_labels_follow_the_history(client, live, h, db):
    short = add_product(db, "SHORT")
    basic = add_product(db, "BASIC")
    seasonal = add_product(db, "SEASONAL")
    add_product(db, "NONE")
    add_sales(db, short, TODAY - timedelta(days=29), TODAY - timedelta(days=1))
    add_sales(db, basic, TODAY - timedelta(days=119), TODAY - timedelta(days=100))
    add_sales(db, seasonal, TODAY - timedelta(days=399), TODAY - timedelta(days=390))
    body = ok(client.get("/api/onboarding/readiness", headers=h))
    by_sku = {p["sku"]: p for p in body["products"]["items"]}
    assert {k: v["readiness"] for k, v in by_sku.items()} == {
        "SHORT": "short", "BASIC": "basic", "SEASONAL": "seasonal", "NONE": "none"}
    assert by_sku["SHORT"]["history_days"] == 30 and by_sku["BASIC"]["history_days"] == 120
    # BASIC: 120 days of history and sales in the last year: forecast. SEASONAL: its sales are
    # all over a year old, so it isn't among the top sellers of the last year.
    assert by_sku["BASIC"]["is_forecast_product"] is True
    assert by_sku["SEASONAL"]["is_forecast_product"] is False
    assert by_sku["SEASONAL"]["forecast_method"].startswith("Moving average (not among the top")
    assert by_sku["SHORT"]["forecast_method"].startswith("Moving average (under 90 days")
    s = body["summary"]
    assert s["by_readiness"] == {"none": 1, "short": 1, "basic": 1, "seasonal": 1}
    assert s["history_days"] == 400 and s["evaluation_min_days"] == 174
    assert any("less than 90 days" in m for m in s["messages"])
    filtered = ok(client.get("/api/onboarding/readiness", params={"readiness": "short"}, headers=h))
    assert [p["sku"] for p in filtered["products"]["items"]] == ["SHORT"]


def test_evaluate_needs_enough_history_then_backtests_the_business_data(client, live, owner, headers_for, db,
                                                                       monkeypatch):
    oh = headers_for(owner)
    p = add_product(db, "RICE")
    add_sales(db, p, TODAY - timedelta(days=60), TODAY - timedelta(days=1))
    r = client.post("/api/onboarding/evaluate", json={}, headers=oh)
    assert r.status_code == 400 and r.json()["error"]["code"] == "not_enough_history"

    add_sales(db, p, TODAY - timedelta(days=239), TODAY - timedelta(days=61))
    seen = {}
    monkeypatch.setattr(backtest_service, "run", lambda db, job_id, run_id, progress=None: seen.setdefault("run", run_id) and {})
    started = ok(client.post("/api/onboarding/evaluate", json={}, headers=oh), 202)
    assert started["forecast_products"] == 1 and seen["run"] == started["run"]["id"]
    run = started["run"]
    first = TODAY - timedelta(days=239)
    assert run["tuning_start"] == (first + timedelta(days=90)).isoformat()
    assert run["test_end"] == (TODAY - timedelta(days=1)).isoformat()  # live: up to yesterday
    assert run["retrain_every_days"] == 28 and run["product_count"] == 1


def test_wizard_status_follows_the_data(client, live, h, db):
    steps = {s["key"]: s for s in ok(client.get("/api/onboarding/status", headers=h))["steps"]}
    assert steps["products"]["state"] == "todo" and steps["go_live"]["state"] == "blocked"
    assert steps["sales"]["state"] == "optional" and steps["evaluate"]["state"] == "blocked"
    ok(post(client, "products", "confirm", "sku,name,price,stock\nA,Apple,10,5\n", h), 201)
    body = ok(client.get("/api/onboarding/status", headers=h))
    steps = {s["key"]: s for s in body["steps"]}
    assert steps["products"]["state"] == "warning"  # no supplier
    assert steps["go_live"]["state"] == "todo" and body["counts"]["products"] == 1


def test_wizard_status_in_simulation_says_switch_first(client, owner, headers_for, sim_clock, frozen):
    body = ok(client.get("/api/onboarding/status", headers=headers_for(owner)))
    assert body["mode"] == "SIMULATION" and all(s["state"] == "blocked" for s in body["steps"])
