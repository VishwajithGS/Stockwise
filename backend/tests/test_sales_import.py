"""CSV sales import: preview (no writes), confirm (valid rows only), and every skip reason."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.models import Role, Sale, SaleSource, StockMovement
from app.services import simulation_service
from tests.conftest import START

HEADER = "Invoice,StockCode,Description,Quantity,InvoiceDate,Price,Customer ID,Country"
TODAY = START + timedelta(days=3)


@pytest.fixture
def shop(db, make_product, add_history, history_span):
    a = make_product(sku="85123A", name="WHITE HANGING HEART T-LIGHT HOLDER")
    b = make_product(sku="22423", name="REGENCY CAKESTAND 3 TIER")
    add_history(a, START - timedelta(days=5), 90)  # starting stock 14
    add_history(b, START - timedelta(days=5), 30)  # starting stock 5
    simulation_service.set_start_date(db, START)
    simulation_service.advance(db, 3)  # today = START + 3
    return a, b


@pytest.fixture
def manager(make_user, headers_for):
    return headers_for(make_user(Role.INVENTORY_MANAGER))


def upload(client, headers, text, step="preview"):
    return client.post(
        f"/api/sales/import/{step}",
        files={"file": ("sales.csv", text.encode("utf-8"), "text/csv")},
        headers=headers,
    )


def csv(*rows: str) -> str:
    return "\n".join([HEADER, *rows]) + "\n"


def d(offset: int, time: str = "10:00") -> str:
    return f"{(START + timedelta(days=offset)).isoformat()} {time}"


GOOD = csv(
    f"900001,85123A,WHITE HANGING HEART,6,{d(1)},2.55,13085,United Kingdom",
    f"900001,22423,REGENCY CAKESTAND,2,{d(2)},12.75,13085,United Kingdom",
)


def test_preview_reports_valid_rows_and_writes_nothing(client, db, manager, shop):
    before = db.scalar(select(func.count()).select_from(StockMovement))
    r = upload(client, manager, GOOD)
    assert r.status_code == 200
    body = r.json()
    assert (body["total_rows"], body["valid_rows"], body["skipped_rows"]) == (2, 2, 0)
    assert body["units"] == 8 and body["revenue"] == "40.80"
    assert body["valid"][0]["product_name"] == "WHITE HANGING HEART T-LIGHT HOLDER"
    assert body["date_from"] == START.isoformat() and body["date_to"] == TODAY.isoformat()
    assert db.scalar(select(func.count()).select_from(StockMovement)) == before


def test_confirm_imports_valid_rows(client, db, manager, shop):
    a, b = shop
    stock_a, stock_b = a.current_stock, b.current_stock
    r = upload(client, manager, GOOD, step="confirm")
    assert r.status_code == 201
    assert r.json()["imported_rows"] == 2
    db.refresh(a)
    db.refresh(b)
    assert (a.current_stock, b.current_stock) == (stock_a - 6, stock_b - 2)
    imported = db.scalars(select(Sale).where(Sale.invoice_no == "900001")).all()
    assert {s.source for s in imported} == {SaleSource.IMPORTED}
    assert sorted(s.sold_at.date() for s in imported) == [START + timedelta(days=1), START + timedelta(days=2)]


@pytest.mark.parametrize(
    "row,reason",
    [
        (f"C900002,85123A,X,-1,{d(1)},2.55,13085,UK", "cancelled_invoices"),
        (f"900003,POST,POSTAGE,1,{d(1)},18.00,13085,UK", "non_product_codes"),
        (f"900004,85123A,X,0,{d(1)},2.55,13085,UK", "non_positive_quantity"),
        (f"900005,85123A,X,1,{d(1)},0,13085,UK", "invalid_price"),
        (f"900006,85123A,X,abc,{d(1)},2.55,13085,UK", "missing_fields"),
        (f"900007,85123A,X,1,not-a-date,2.55,13085,UK", "missing_fields"),
        (f"900008,99999Z,X,1,{d(1)},2.55,13085,UK", "unknown_product"),
        (f"900009,85123A,X,1,{d(-1)},2.55,13085,UK", "before_start_date"),
        (f"900010,85123A,X,1,{d(4)},2.55,13085,UK", "after_today"),
        (f"900011,85123A,X,999,{d(1)},2.55,13085,UK", "insufficient_stock"),
    ],
)
def test_each_skip_reason(client, manager, shop, row, reason):
    body = upload(client, manager, csv(row)).json()
    assert body["valid_rows"] == 0
    assert body["skipped"][0]["reason"] == reason
    assert body["skipped"][0]["row"] == 2
    assert body["skipped"][0]["message"]


def test_duplicates_and_inactive_products(client, db, manager, shop):
    a, b = shop
    b.is_active = False
    db.commit()
    line = f"900020,85123A,X,1,{d(1)},2.55,13085,UK"
    body = upload(client, manager, csv(line, line, f"900021,22423,X,1,{d(1)},12.75,13085,UK")).json()
    assert body["valid_rows"] == 1
    assert body["skipped_by_reason"] == {"duplicate_lines": 1, "product_inactive": 1}


def test_stock_check_keeps_earliest_rows(client, manager, shop):
    # Product B has 5 units: the earlier row (4) fits, the later one (3) does not.
    body = upload(client, manager, csv(
        f"900030,22423,X,3,{d(2)},12.75,13085,UK",
        f"900031,22423,X,4,{d(1)},12.75,13085,UK",
    )).json()
    assert [r["invoice"] for r in body["valid"]] == ["900031"]
    assert body["skipped"][0]["invoice"] == "900030" and body["skipped"][0]["reason"] == "insufficient_stock"


def test_confirm_with_mixed_rows_imports_only_valid_ones(client, db, manager, shop):
    text = csv(
        f"900040,85123A,X,2,{d(1)},2.55,13085,UK",
        f"900041,POST,POSTAGE,1,{d(1)},18.00,13085,UK",
    )
    body = upload(client, manager, text, step="confirm").json()
    assert (body["imported_rows"], body["skipped_rows"]) == (1, 1)
    assert db.scalar(select(func.count()).select_from(Sale).where(Sale.invoice_no == "900041")) == 0


def test_confirm_with_no_valid_rows_is_rejected(client, manager, shop):
    r = upload(client, manager, csv(f"900050,POST,POSTAGE,1,{d(1)},18.00,13085,UK"), step="confirm")
    assert r.status_code == 400 and r.json()["error"]["code"] == "nothing_to_import"


def test_header_names_are_flexible_and_optional_columns_optional(client, manager, shop):
    text = "invoice, stock_code ,quantity,invoice date,PRICE\n" f"900060,85123a,1,{d(1)},2.55\n"
    body = upload(client, manager, text).json()
    assert body["valid_rows"] == 1  # lower-case code matched too


@pytest.mark.parametrize(
    "text,code",
    [
        ("Invoice,StockCode,Quantity\n1,2,3\n", "missing_columns"),
        (HEADER + "\n", "empty_file"),
        ("", "empty_file"),
    ],
)
def test_unusable_files(client, manager, shop, text, code):
    r = upload(client, manager, text)
    assert r.status_code == 400 and r.json()["error"]["code"] == code


def test_too_many_rows(client, manager, shop, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "IMPORT_MAX_ROWS", 1)
    r = upload(client, manager, GOOD)
    assert r.json()["error"]["code"] == "too_many_rows"


def test_import_is_for_managers_only(client, make_user, headers_for, shop):
    r = upload(client, headers_for(make_user(Role.SALES_STAFF)), GOOD)
    assert r.status_code == 403
