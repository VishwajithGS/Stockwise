"""Onboarding file handling, without the database: reading CSV and Excel, column
auto-detection, number cleaning, date-format detection (including the ambiguous
case), wide-format reshaping and the templates."""

import io

import pandas as pd
import pytest
from openpyxl import Workbook

from app.data.onboarding import columns, files, templates, values, wide
from app.data.onboarding.fields import Kind, fields_for

BIG = 10**7


def read(text: str, name: str = "f.csv", **kw) -> files.Table:
    return files.read_table(text.encode("utf-8"), name, max_bytes=kw.get("max_bytes", BIG),
                            max_rows=kw.get("max_rows", BIG))


def xlsx(rows: list[list]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Stock"
    for r in rows:
        sheet.append(r)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


# ---------- reading files ----------


def test_csv_cells_are_text_and_row_numbers_match_the_spreadsheet():
    t = read("Item Code,Qty,,Rate\nA1,2,,\"1,200\"\n\n B2 , 3 ,, \n")
    assert t.columns == ["Item Code", "Qty", "Rate"]  # the column without header or values is dropped
    assert t.frame["__row"].tolist() == [2, 4]  # the blank line 3 is skipped, numbering kept
    assert t.frame["Item Code"].tolist() == ["A1", "B2"]
    assert t.frame["Rate"].tolist() == ["1,200", None]


def test_semicolon_and_tab_separated_files_are_read():
    assert read("Name;Lead\nSharma;5\n").frame["Lead"].tolist() == ["5"]
    assert read("Name\tLead\nSharma\t5\n").frame["Name"].tolist() == ["Sharma"]


def test_excel_and_csv_give_the_same_table():
    from datetime import datetime

    content = xlsx([["SKU", "Price", "Date"], ["A1", 650, datetime(2025, 4, 3)], ["B2", 12.5, datetime(2025, 4, 4, 10, 30)]])
    t = files.read_table(content, "stock.xlsx", max_bytes=BIG, max_rows=BIG)
    assert t.file_type == "xlsx" and t.sheets == ["Stock"] and t.sheet == "Stock"
    c = read("SKU,Price,Date\nA1,650,2025-04-03\nB2,12.5,2025-04-04 10:30:00\n")
    pd.testing.assert_frame_equal(t.frame, c.frame)


def test_unusable_files_are_rejected_with_a_reason():
    with pytest.raises(files.FileError) as e:
        read("a,b\n1,2\n3,4\n", max_rows=1)
    assert e.value.code == "too_many_rows"
    with pytest.raises(files.FileError) as e:
        read("a,b\n1,2\n", max_bytes=3)
    assert e.value.code == "file_too_large"
    with pytest.raises(files.FileError) as e:
        read("sku,name\n")
    assert e.value.code == "empty_file"
    with pytest.raises(files.FileError) as e:
        files.read_table(b"\xd0\xcf\x11\xe0", "old.xls", max_bytes=BIG, max_rows=BIG)
    assert e.value.code == "unsupported_file"
    with pytest.raises(files.FileError) as e:
        files.read_table(xlsx([["a"], [1]]), "x.xlsx", sheet="Nope", max_bytes=BIG, max_rows=BIG)
    assert e.value.code == "unknown_sheet"


# ---------- columns ----------


def test_common_column_names_are_detected_in_any_order():
    products = columns.suggest(fields_for(Kind.PRODUCTS),
                               ["Vendor", "Group", "Cost Price", "Qty", "Rate", "Item Name", "Item Code", "Notes"])
    assert products == {"sku": "Item Code", "name": "Item Name", "unit_price": "Rate", "current_stock": "Qty",
                        "unit_cost": "Cost Price", "category": "Group", "supplier": "Vendor"}
    sales = columns.suggest(fields_for(Kind.SALES), ["Bill Date", "Bill No", "Product Code", "Qty", "Rate", "Remarks"])
    assert sales == {"date": "Bill Date", "sku": "Product Code", "quantity": "Qty", "unit_price": "Rate",
                     "invoice_no": "Bill No", "product_name": None}
    assert columns.suggest(fields_for(Kind.SALES), ["Invoice Date", "Item Code", "QTY", "Price"])["date"] == "Invoice Date"


def test_close_spellings_match_and_a_column_is_used_once():
    m = columns.suggest(fields_for(Kind.SALES), ["Dates", "SKU", "Qnty", "Unit Prices"])
    assert m["date"] == "Dates" and m["quantity"] == "Qnty" and m["unit_price"] == "Unit Prices"
    m = columns.suggest(fields_for(Kind.PRODUCTS), ["Code", "Description", "Price", "Stock"])
    assert m["sku"] == "Code" and m["name"] == "Description"
    assert len({v for v in m.values() if v}) == sum(1 for v in m.values() if v)


def test_mapping_problems_are_reported():
    fields = fields_for(Kind.SUPPLIERS)
    problems = columns.check_mapping(fields, ["A", "B"], {"name": "A", "avg_lead_time_days": "A", "email": "Z",
                                                          "colour": "B"})
    assert any("both" in p for p in problems)
    assert any("no column 'Z'" in p for p in problems)
    assert any("'colour'" in p for p in problems)


# ---------- numbers ----------


@pytest.mark.parametrize("raw, number", [
    ("₹1,200.50", 1200.50), ("1,20,000", 120000.0), ("Rs. 450", 450.0), ("INR 99", 99.0), ("£3.10", 3.10),
    ("$ 1,234,567.8", 1234567.8), (" 7 ", 7.0), ("(120)", -120.0), ("0", 0.0), ("€5", 5.0),
])
def test_numbers_lose_currency_symbols_and_thousand_separators(raw, number):
    assert values.clean_number(raw) == (pytest.approx(number), None)


@pytest.mark.parametrize("raw", ["1.200,50", "12,5", "1,2345", "abc", "12 kg", "1.2.3"])
def test_numbers_that_would_need_a_guess_are_errors(raw):
    number, error = values.clean_number(raw)
    assert number is None and error


def test_blank_numbers_are_missing_not_errors():
    assert values.clean_number(None) == (None, None)
    assert values.clean_number("₹") == (None, None)


# ---------- dates ----------


def detect(*xs):
    return values.detect_format(pd.Series(list(xs), dtype=object))


def test_unambiguous_date_formats_are_detected_per_column():
    assert detect("2025-04-03", "2025-04-13 10:30").format == "YYYY-MM-DD"
    assert detect("2025-04-03T09:15:00").format == "YYYY-MM-DD"
    assert detect("13/04/2025", "03/04/2025").format == "DD/MM/YYYY"  # 13 can only be a day
    assert detect("04/13/2025", "04/03/2025").format == "MM/DD/YYYY"
    assert detect("03-04-2025", "25-12-2024").format == "DD-MM-YYYY"
    assert detect("03-Apr-2025", "3-apr-2025").format == "DD-Mon-YYYY"
    assert detect("03 Apr 2025").format == "DD Mon YYYY"
    assert detect("03.04.2025").format == "DD.MM.YYYY"


def test_ambiguous_dates_are_never_guessed():
    d = detect("03/04/2025", "05/06/2025")
    assert d.status == "ambiguous" and d.format is None
    assert set(d.candidates) == {"DD/MM/YYYY", "MM/DD/YYYY"}
    # Formats that read every value to the same dates are not a real choice.
    assert detect("01/01/2025", "02/02/2025").status == "ok"


def test_partly_readable_and_unreadable_date_columns():
    d = detect("2025-04-03", "next tuesday")
    assert d.status == "partial" and d.format == "YYYY-MM-DD"
    assert detect("soon", "later").status == "unreadable"


def test_the_chosen_format_is_applied():
    s = pd.Series(["03/04/2025", "13/04/2025 10:00", None], dtype=object)
    days = values.parse_dates(s, "DD/MM/YYYY")
    assert days[0] == pd.Timestamp(2025, 4, 3) and days[1] == pd.Timestamp(2025, 4, 13, 10) and pd.isna(days[2])
    assert values.parse_dates(pd.Series(["03/04/2025"], dtype=object), "MM/DD/YYYY")[0] == pd.Timestamp(2025, 3, 4)


# ---------- wide format ----------


def test_wide_sales_are_reshaped_into_one_row_per_product_and_day():
    t = read("SKU,Name,2025-04-01,2025-04-02,2025-04-03,Total\nRICE,Rice,3,,2,5\nDAL,Dal,0,1,,1\n")
    mapping = {"sku": "SKU", "product_name": "Name", "unit_price": None}
    dated = wide.date_columns(t.columns, {"SKU", "Name"})
    assert dated == ["2025-04-01", "2025-04-02", "2025-04-03"]  # "Total" is not a date
    long = wide.reshape(t.frame, mapping, dated, "YYYY-MM-DD")
    got = list(zip(long["sku"], long["date"], long["quantity"], long["__row"]))
    # blank and zero cells are not sales; row numbers point at the product's row
    assert got == [("RICE", "2025-04-01", "3", 2), ("RICE", "2025-04-03", "2", 2), ("DAL", "2025-04-02", "1", 3)]


def test_ambiguous_date_headers_need_a_choice():
    assert wide.detect_header_format(["03/04/2025", "04/04/2025"]).status == "ambiguous"
    long = wide.reshape(read("SKU,03/04/2025,04/04/2025\nA,1,2\n").frame, {"sku": "SKU"},
                        ["03/04/2025", "04/04/2025"], "MM/DD/YYYY")
    assert long["date"].tolist() == ["2025-03-04", "2025-04-04"]


# ---------- templates ----------


@pytest.mark.parametrize("name", list(templates.TEMPLATES))
def test_templates_map_every_column_exactly(name):
    t = read(templates.render(name))
    kind = templates.kind_of(name)
    is_wide = name == "sales_wide"
    fields = fields_for(kind, wide=is_wide)
    mapping = columns.suggest(fields, t.columns)
    used = {c for c in mapping.values() if c}
    if is_wide:
        used |= set(wide.date_columns(t.columns, used))
    assert used == set(t.columns)
    assert all(mapping[f.key] for f in fields if f.need.value == "required")
