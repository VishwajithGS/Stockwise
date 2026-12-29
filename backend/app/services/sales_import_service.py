"""Importing sales from a CSV file: preview first, then confirm.

Expected columns (the Online Retail II headers; case and spacing don't matter):
    Invoice, StockCode, Quantity, InvoiceDate, Price       required
    Description, Customer ID, Country                      optional

Each row is checked in this order and skipped with a reason on the first failure:
  1. The dataset cleaning rules (app/data/cleaning.py, the same functions the
     pipeline uses): missing fields, cancelled invoices, non-product codes,
     non-positive quantity, invalid price, duplicate lines, cancelled originals.
     Outlier capping is not applied: a small file has no meaningful per-product
     statistics.
  2. The stock code must be an active product.
  3. The date must be between the simulation start date and simulated today.
  4. There must be enough stock (rows are taken in time order per product).

Preview writes nothing. Confirm re-checks everything with the products locked,
then imports the valid rows in one transaction: IMPORTED sales and SALE stock
movements (recorded at the simulated "now"; each sale keeps its CSV time).
"""

import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pandas as pd
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.core import business
from app.core.config import settings
from app.core.errors import BadRequestError
from app.data.cleaning import first_failing_rule
from app.data.loading import normalise_raw
from app.models.enums import MovementReason, SaleSource
from app.models.product import Product
from app.models.sale import Sale
from app.models.user import User
from app.schemas.sale import ImportReport, ImportResult, ImportRow, ImportSkippedRow
from app.services import clock_service, inventory_service
from app.services.inventory_service import StockChange

REQUIRED = ["Invoice", "StockCode", "Quantity", "InvoiceDate", "Price"]
OPTIONAL = ["Description", "Customer ID", "Country"]
MAX_VALID_SHOWN = 200
MAX_SKIPPED_SHOWN = 500

REASON_MESSAGES = {
    "missing_fields": "Missing invoice, stock code, quantity, date or price (or one could not be read).",
    "cancelled_invoices": "Cancellation line (invoice number starts with 'C').",
    "non_product_codes": "Not a product (postage, fee, discount, adjustment, voucher, ...).",
    "non_positive_quantity": "Quantity must be positive.",
    "invalid_price": "Price must be at least GBP 0.01.",
    "duplicate_lines": "Exact duplicate of an earlier line in the file.",
    "cancelled_originals": "Cancelled later in the same file.",
    "unknown_product": "No product with this stock code.",
    "product_inactive": "The product is inactive.",
    "before_start_date": "Dated before the timeline started (the simulation start date, or the day live setup started).",
    "after_today": "Dated after simulated today.",
    "insufficient_stock": "Not enough stock for this row.",
}


def _key(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


_COLUMN_KEYS = {_key(c): c for c in REQUIRED + OPTIONAL} | {"customerid": "Customer ID"}


def parse_csv(content: bytes) -> pd.DataFrame:
    """Read the file into the pipeline's normalised columns plus `row` (the CSV
    line number, header = 1). Raises BadRequestError for unusable files."""
    if len(content) > settings.IMPORT_MAX_BYTES:
        raise BadRequestError(
            f"The file is larger than {settings.IMPORT_MAX_BYTES // 1_000_000} MB.",
            code="file_too_large",
        )
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    try:
        raw = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False, skipinitialspace=True)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, ValueError) as exc:
        raise BadRequestError("The file could not be read as CSV.", code="invalid_csv") from exc

    renamed = {col: _COLUMN_KEYS[_key(col)] for col in raw.columns if _key(col) in _COLUMN_KEYS}
    raw = raw.rename(columns=renamed)
    missing = [c for c in REQUIRED if c not in raw.columns]
    if missing:
        raise BadRequestError(
            f"Missing column(s): {', '.join(missing)}.",
            code="missing_columns",
            details={"missing": missing, "required": REQUIRED, "optional": OPTIONAL},
        )
    if raw.empty:
        raise BadRequestError("The file has no data rows.", code="empty_file")
    if len(raw) > settings.IMPORT_MAX_ROWS:
        raise BadRequestError(
            f"The file has more than {settings.IMPORT_MAX_ROWS:,} rows.", code="too_many_rows"
        )

    for col in OPTIONAL:
        if col not in raw.columns:
            raw[col] = ""
    raw = raw.replace({"": None})
    # Dates: ISO first (2011-01-04 10:15), then other common forms, day first (UK).
    text_dates = raw["InvoiceDate"].astype("string").str.strip()
    parsed = pd.to_datetime(text_dates, errors="coerce", format="ISO8601")
    fallback = pd.to_datetime(text_dates[parsed.isna()], errors="coerce", format="mixed", dayfirst=True)
    raw["InvoiceDate"] = parsed.fillna(fallback)

    df = normalise_raw(raw)
    df["row"] = raw.index + 2
    return df


@dataclass
class _Checked:
    valid: pd.DataFrame
    skipped: pd.DataFrame  # with reason
    products: dict[str, Product]
    date_from: date
    date_to: date


def _check(db: Session, df: pd.DataFrame, *, lock: bool) -> _Checked:
    state = clock_service.get_state(db)
    if state is None:
        raise BadRequestError("Set a start date before importing sales.", code="clock_not_started")
    # Simulation: the timeline's start date to simulated today. Live: the day live
    # setup started (start_date is set to it) to today.
    date_from, date_to = state.start_date, clock_service.get_today(db)

    reasons = first_failing_rule(df)

    codes = sorted({c for c in df.loc[reasons.isna(), "stock_code"].dropna().unique()})
    products: dict[str, Product] = {}
    if codes:
        query = select(Product).where(func.upper(Product.sku).in_(codes)).order_by(Product.id)
        if lock:
            query = query.with_for_update()
        products = {p.sku.upper(): p for p in db.scalars(query)}

    # App checks on the rows that passed the cleaning rules, in time order so the
    # stock check keeps the earliest rows when stock runs out.
    remaining = {code: p.current_stock for code, p in products.items()}
    passed = df[reasons.isna()].sort_values(["invoice_date", "row"])
    for idx, code, when, qty in zip(
        passed.index, passed["stock_code"], passed["invoice_date"], passed["quantity"]
    ):
        product = products.get(code)
        if product is None:
            reasons[idx] = "unknown_product"
        elif not product.is_active:
            reasons[idx] = "product_inactive"
        elif when.date() < date_from:
            reasons[idx] = "before_start_date"
        elif when.date() > date_to:
            reasons[idx] = "after_today"
        elif remaining[code] < int(qty):
            reasons[idx] = "insufficient_stock"
        else:
            remaining[code] -= int(qty)

    out = df.assign(reason=reasons)
    return _Checked(
        valid=out[out["reason"].isna()].sort_values(["invoice_date", "row"]),
        skipped=out[out["reason"].notna()].sort_values("row"),
        products=products,
        date_from=date_from,
        date_to=date_to,
    )


def _value(v):
    return None if pd.isna(v) else v


def _row(r, products: dict[str, Product]) -> dict:
    product = products.get(r.stock_code) if isinstance(r.stock_code, str) else None
    when = _value(r.invoice_date)
    price = _value(r.price)
    qty = _value(r.quantity)
    return {
        "row": int(r.row),
        "invoice": _value(r.invoice),
        "stock_code": _value(r.stock_code),
        "product_id": product.id if product else None,
        "product_name": product.name if product else None,
        "quantity": int(qty) if qty is not None else None,
        "unit_price": Decimal(str(round(price, 2))) if price is not None else None,
        # The file's times are business-local (UTC for the dataset).
        "sold_at": when.to_pydatetime().replace(tzinfo=business.current().zone) if when is not None else None,
    }


def _report(checked: _Checked, total_rows: int) -> dict:
    valid, skipped = checked.valid, checked.skipped
    units = int(valid["quantity"].sum()) if len(valid) else 0
    revenue = sum(
        (Decimal(str(round(p, 2))) * int(q) for p, q in zip(valid["price"], valid["quantity"])),
        Decimal("0.00"),
    )
    return {
        "total_rows": total_rows,
        "valid_rows": len(valid),
        "skipped_rows": len(skipped),
        "units": units,
        "revenue": revenue,
        "skipped_by_reason": {str(k): int(v) for k, v in skipped["reason"].value_counts().items()},
        "valid": [ImportRow(**_row(r, checked.products)) for r in valid.head(MAX_VALID_SHOWN).itertuples()],
        "skipped": [
            ImportSkippedRow(
                **_row(r, checked.products), reason=r.reason, message=REASON_MESSAGES[r.reason]
            )
            for r in skipped.head(MAX_SKIPPED_SHOWN).itertuples()
        ],
        "date_from": checked.date_from,
        "date_to": checked.date_to,
    }


def preview(db: Session, content: bytes) -> ImportReport:
    df = parse_csv(content)
    return ImportReport(**_report(_check(db, df, lock=False), len(df)))


def confirm(db: Session, content: bytes, user: User) -> ImportResult:
    clock_service.require_clock_idle(db)
    df = parse_csv(content)
    checked = _check(db, df, lock=True)
    valid = checked.valid
    if valid.empty:
        db.rollback()
        raise BadRequestError("No valid rows to import.", code="nothing_to_import")

    now = clock_service.get_now(db)
    rows = [_row(r, checked.products) for r in valid.itertuples()]
    inventory_service.apply_stock_changes(
        db,
        [
            StockChange(
                product_id=r["product_id"],
                change=-r["quantity"],
                reason=MovementReason.SALE,
                reference_id=r["invoice"],
                user_id=user.id,
                note=f"CSV import (sale dated {r['sold_at'].date().isoformat()})",
                occurred_at=now,
            )
            for r in rows
        ],
    )
    db.execute(
        insert(Sale),
        [
            {
                "product_id": r["product_id"],
                "quantity": r["quantity"],
                "unit_price": r["unit_price"],
                "invoice_no": r["invoice"],
                "sold_at": r["sold_at"],
                "source": SaleSource.IMPORTED,
                "user_id": user.id,
            }
            for r in rows
        ],
    )
    db.commit()
    return ImportResult(**_report(checked, len(df)), imported_rows=len(rows))

