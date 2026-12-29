"""Onboarding imports in live mode: suppliers -> products -> sales history.

Each import has three steps, and the browser sends the file again for each one:
    inspect   read the file; columns, a sample and the suggested column mapping
    preview   the rows as they will be imported, with errors, skips and warnings;
              writes nothing
    confirm   check everything again and write it. Suppliers and products are
              written in the request, in one transaction. A sales history (up to
              500,000 lines) is stored in onboarding_uploads and written by the
              `onboarding.import_sales` job, also in one transaction. Either way a
              failure writes nothing.

Every row is checked in a fixed order; the first problem decides what happens
to it: ERROR (fix the file), SKIP (by design: it already exists, a return, an
unknown SKU you chose to skip) or IMPORT, possibly with a WARNING (imported, but
something was assumed). Rows that can't be imported never block the others;
missing required columns and ambiguous dates block the whole import.

Rules (figures in ASSUMPTIONS.md section 14):
- Suppliers: name and average lead time required; the lead time variation
  defaults to 20% of the average. A supplier whose name exists already is kept as
  it is (skip). Names are compared ignoring case.
- Products: SKU, name, price and current stock required. Current stock is
  recorded as an INITIAL stock movement through the inventory service. A missing
  purchase cost is estimated as 60% of the price and marked synthetic. Missing
  categories are created; a supplier is matched by name (an unknown name is a
  warning: the product has no supplier). Existing SKUs are kept as they are.
- Sales history: date, SKU, quantity and price required; the invoice number is
  recommended (basket analysis needs it). The dataset cleaning functions are
  reused: non-positive quantities (returns) and prices below 0.01 are skipped, and
  exact duplicate lines when invoice numbers are present. The Online Retail II
  rules for cancellations ('C' invoices) and non-product codes are off unless
  chosen. A date without a time is placed at midday, business time (today: at now). Lines dated
  after now, and lines already imported (same product, time, quantity and
  invoice), are refused. History is stored as IMPORTED sales and does not change
  stock: current stock comes from the products import.
"""

from __future__ import annotations

import io
import json
import logging
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pandas as pd
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core import business
from app.core.config import settings
from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.data import cleaning
from app.data.onboarding import columns as colmatch
from app.data.onboarding import files, templates, values, wide
from app.data.onboarding.fields import Field as ImportField
from app.data.onboarding.fields import Kind, Need, fields_for, required_keys
from app.models.backtest import BacktestRun
from app.models.category import Category
from app.models.enums import MovementReason, SaleSource
from app.models.onboarding import OnboardingUpload
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.onboarding import ImportOptions
from app.services import calendar_service, clock_service, inventory_service, job_service
from app.services.inventory_service import StockChange

logger = logging.getLogger(__name__)

SALES_JOB = "onboarding.import_sales"
PREVIEW_ROWS = 20
MAX_ISSUES_SHOWN = 200
SAMPLE_ROWS = 5
ESTIMATED_COST_SHARE = 0.60
DATE_ONLY_HOUR = 12
MAX_LEAD_TIME_DAYS = 365
COPY_CHUNK_ROWS = 50_000


def limits(kind: Kind) -> tuple[int, int]:
    if kind is Kind.SALES:
        return settings.ONBOARDING_SALES_MAX_BYTES, settings.ONBOARDING_SALES_MAX_ROWS
    return settings.ONBOARDING_MAX_BYTES, settings.ONBOARDING_MAX_ROWS


def require_live(db: Session) -> None:
    if not clock_service.is_live(db):
        raise ConflictError("Imports are for live mode: switch to live in Settings first. "
                            "The simulation uses the dataset.", code="not_live")


def read(kind: Kind, content: bytes, filename: str | None, sheet: str | None = None) -> files.Table:
    max_bytes, max_rows = limits(kind)
    try:
        return files.read_table(content, filename, sheet=sheet, max_bytes=max_bytes, max_rows=max_rows)
    except files.FileError as exc:
        raise BadRequestError(str(exc), code=exc.code, details=exc.details) from exc


def _field_info(fields: tuple[ImportField, ...]) -> list[dict]:
    return [{"key": f.key, "label": f.label, "need": f.need.value, "description": f.description,
             "example": f.example} for f in fields]


def _plain(v: Any) -> Any:
    if v is None or v is pd.NaT or v is pd.NA or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    if hasattr(v, "item"):  # numpy scalars
        return v.item()
    return v


# ---------- inspect ----------


def inspect(db: Session, kind: Kind, content: bytes, filename: str | None, sheet: str | None = None) -> dict:
    require_live(db)
    table = read(kind, content, filename, sheet)
    fields = fields_for(kind)
    suggested = colmatch.suggest(fields, table.columns)
    wide_fields: tuple[ImportField, ...] = ()
    wide_mapping: dict[str, str | None] = {}
    layout = "long"
    if kind is Kind.SALES:
        wide_fields = fields_for(kind, wide=True)
        wide_mapping = colmatch.suggest(wide_fields, table.columns)
        dated = wide.date_columns(table.columns, {c for c in wide_mapping.values() if c})
        if len(dated) >= 2 and suggested.get("date") is None:
            layout = "wide"
    max_bytes, max_rows = limits(kind)
    sample = table.frame.head(SAMPLE_ROWS)
    return {
        "kind": kind.value,
        "file_type": table.file_type,
        "sheets": table.sheets,
        "sheet": table.sheet,
        "columns": table.columns,
        "rows": len(table.frame),
        "sample": [{c: _plain(r[c]) for c in table.columns} for _, r in sample.iterrows()],
        "fields": _field_info(fields),
        "suggested_mapping": suggested,
        "suggested_layout": layout,
        "wide_fields": _field_info(wide_fields),
        "wide_suggested_mapping": wide_mapping,
        "date_formats": values.date_format_options(),
        "max_rows": max_rows,
        "max_bytes": max_bytes,
    }


# ---------- row bookkeeping ----------


class Rows:
    """Status of every row. The first problem found decides it (see the module doc)."""

    def __init__(self, index: pd.Index):
        def empty() -> pd.Series:
            return pd.Series(None, index=index, dtype=object)

        self.status = pd.Series("import", index=index, dtype=object)
        self.code, self.message, self.column = empty(), empty(), empty()
        self.wcode, self.warning, self.wcolumn = empty(), empty(), empty()

    @property
    def ok(self) -> pd.Series:
        return self.status == "import"

    def _set(self, mask: pd.Series, status: str, code: str, message: Any, column: str | None) -> None:
        m = mask.fillna(False).astype(bool) & self.ok
        if not m.any():
            return
        self.status[m] = status
        self.code[m] = code
        self.message[m] = message[m] if isinstance(message, pd.Series) else message
        self.column[m] = column

    def error(self, mask, code: str, message: Any, column: str | None = None) -> None:
        self._set(mask, "error", code, message, column)

    def skip(self, mask, code: str, message: Any, column: str | None = None) -> None:
        self._set(mask, "skip", code, message, column)

    def warn(self, mask, code: str, message: Any, column: str | None = None) -> None:
        m = mask.fillna(False).astype(bool) & self.ok & self.wcode.isna()
        if not m.any():
            return
        self.wcode[m] = code
        self.warning[m] = message[m] if isinstance(message, pd.Series) else message
        self.wcolumn[m] = column


@dataclass
class Analysis:
    kind: Kind
    table: files.Table
    layout: str
    mapping: dict[str, str | None]
    fields: tuple[ImportField, ...]
    blocking: list[dict] = field(default_factory=list)
    notices: list[dict] = field(default_factory=list)
    date: dict | None = None
    frame: pd.DataFrame | None = None  # interpreted values, one row per line to import
    rows: Rows | None = None
    totals: dict = field(default_factory=dict)
    shown: list[str] = field(default_factory=list)  # value columns shown in the preview
    extra: dict = field(default_factory=dict)

    @property
    def importable(self) -> pd.DataFrame:
        if self.frame is None or self.rows is None:
            return pd.DataFrame()
        return self.frame[self.rows.ok]

    @property
    def can_confirm(self) -> bool:
        return not self.blocking and self.rows is not None and bool(self.rows.ok.any())


class Reader:
    """Typed column readers that record problems in `rows`.

    `source` maps each field to the frame column holding it; `display` to the
    file's header named in messages (they differ for reshaped sales files)."""

    def __init__(self, frame: pd.DataFrame, source: dict[str, str | None], labels: dict[str, str], rows: Rows,
                 display: dict[str, str | None] | None = None):
        self.frame, self.source, self.rows, self.labels = frame, source, rows, labels
        self.display = display if display is not None else source

    def column(self, key: str) -> str | None:
        return self.display.get(key)

    def raw(self, key: str) -> pd.Series:
        col = self.source.get(key)
        if col is None:
            return pd.Series(None, index=self.frame.index, dtype=object)
        return self.frame[col]

    def text(self, key: str, *, required: bool = False, max_len: int | None = None) -> pd.Series:
        s = self.raw(key)
        label, col = self.labels[key], self.column(key)
        if required:
            self.rows.error(s.isna(), "missing_value", f"{label} is empty.", col)
        if max_len is not None:
            self.rows.error(s.notna() & (s.str.len() > max_len), "too_long",
                            f"{label} is longer than {max_len} characters.", col)
        return s

    def number(self, key: str, *, required: bool = False, minimum: float | None = None,
               maximum: float | None = None, whole: bool = False, minimum_message: str | None = None) -> pd.Series:
        s = self.raw(key)
        label, col = self.labels[key], self.column(key)
        numbers, problems = values.clean_numbers(s)
        self.rows.error(problems.notna(), "invalid_number", problems.map(lambda m: f"{label}: {m}" if m else m), col)
        if required:
            self.rows.error(s.isna() | numbers.isna(), "missing_value", f"{label} is empty.", col)
        if whole:
            self.rows.error(numbers.notna() & (numbers % 1 != 0), "not_whole", f"{label} must be a whole number.", col)
        if minimum is not None:
            self.rows.error(numbers < minimum, "out_of_range",
                            minimum_message or f"{label} must be at least {minimum:g}.", col)
        if maximum is not None:
            self.rows.error(numbers > maximum, "out_of_range", f"{label} must be at most {maximum:g}.", col)
        return numbers


def _resolve_mapping(kind: Kind, table: files.Table, opts: ImportOptions, a: Analysis) -> None:
    wide_layout = kind is Kind.SALES and opts.layout == "wide"
    a.fields = fields_for(kind, wide=wide_layout)
    suggested = colmatch.suggest(a.fields, table.columns)
    mapping = {f.key: suggested.get(f.key) for f in a.fields}
    if opts.mapping is not None:
        # Keys of the other sales layout are ignored (the wizard keeps both).
        given = {k: v for k, v in opts.mapping.items() if k in {f.key for f in fields_for(kind)}}
        mapping = {f.key: given.get(f.key) for f in a.fields}
        problems = colmatch.check_mapping(a.fields, table.columns, mapping)
        if problems:
            a.blocking.append({"code": "invalid_mapping", "message": " ".join(problems), "details": {"problems": problems}})
    a.mapping = mapping
    missing = [f for f in a.fields if f.need is Need.REQUIRED and not mapping.get(f.key)]
    if missing:
        labels = [f.label for f in missing]
        a.blocking.append({
            "code": "missing_columns",
            "message": f"No column chosen for: {', '.join(labels)}. Choose the column in the mapping, or add it to the file.",
            "details": {"missing": [f.key for f in missing], "labels": labels},
        })
    for f in a.fields:
        if f.need is Need.RECOMMENDED and not mapping.get(f.key):
            a.notices.append({"code": "missing_recommended", "message": f"No {f.label.lower()} column. {f.description}",
                              "details": {"field": f.key}})


def analyse(db: Session, kind: Kind, table: files.Table, opts: ImportOptions) -> Analysis:
    a = Analysis(kind=kind, table=table, layout=opts.layout if kind is Kind.SALES else "long", mapping={}, fields=())
    _resolve_mapping(kind, table, opts, a)
    if any(b["code"] in ("missing_columns", "invalid_mapping") for b in a.blocking):
        return a
    if kind is Kind.SUPPLIERS:
        _suppliers(db, table.frame, a)
    elif kind is Kind.PRODUCTS:
        _products(db, table.frame, a)
    else:
        _sales(db, table, opts, a)
    if a.rows is not None:
        a.totals.update({
            "rows": len(a.rows.status),
            "to_import": int(a.rows.ok.sum()),
            "skipped": int((a.rows.status == "skip").sum()),
            "errors": int((a.rows.status == "error").sum()),
            "warnings": int((a.rows.ok & a.rows.wcode.notna()).sum()),
        })
        if not a.blocking and not a.rows.ok.any():
            a.notices.append({"code": "nothing_to_import", "message": "No row can be imported.", "details": {}})
    return a


# ---------- suppliers ----------


def _labels(fields: tuple[ImportField, ...]) -> dict[str, str]:
    return {f.key: f.label for f in fields}


def _casefold(s: pd.Series) -> pd.Series:
    return s.map(lambda v: v.casefold() if isinstance(v, str) else None)


def _suppliers(db: Session, frame: pd.DataFrame, a: Analysis) -> None:
    rows = Rows(frame.index)
    r = Reader(frame, a.mapping, _labels(a.fields), rows)
    name = r.text("name", required=True, max_len=200)
    lead = r.number("avg_lead_time_days", required=True, minimum=0, maximum=MAX_LEAD_TIME_DAYS)
    std = r.number("lead_time_std_days", minimum=0, maximum=MAX_LEAD_TIME_DAYS)
    contact = r.text("contact_name", max_len=120)
    email = r.text("email", max_len=255)
    phone = r.text("phone", max_len=50)

    key = _casefold(name)
    rows.error(key.notna() & key.duplicated(keep="first"), "duplicate_in_file",
               "The same supplier name appears earlier in the file.", r.column("name"))
    existing = {n.casefold() for n in db.scalars(select(Supplier.name))}
    rows.skip(key.isin(existing), "exists", "A supplier with this name exists already; it is kept as it is.",
              r.column("name"))
    bad_email = email.notna() & ~email.fillna("").str.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+")
    rows.warn(bad_email, "invalid_email", "The email doesn't look valid, so it is left out.", r.column("email"))
    defaulted = std.isna() & lead.notna()
    a.frame = pd.DataFrame({
        "__row": frame["__row"],
        "name": name,
        "avg_lead_time_days": lead,
        "lead_time_std_days": std.where(~defaulted, (lead * 0.2).round(2)),
        "contact_name": contact,
        "email": email.where(~bad_email, None),
        "phone": phone,
    })
    a.rows = rows
    a.shown = ["name", "avg_lead_time_days", "lead_time_std_days", "contact_name", "email", "phone"]
    a.totals["lead_time_std_defaulted"] = int((defaulted & rows.ok).sum())


def _write_suppliers(db: Session, a: Analysis) -> int:
    new = a.importable
    db.add_all([
        Supplier(name=r.name, avg_lead_time_days=float(r.avg_lead_time_days),
                 lead_time_std_days=float(r.lead_time_std_days), contact_name=_plain(r.contact_name),
                 email=_plain(r.email), phone=_plain(r.phone), is_synthetic=False)
        for r in new.itertuples()
    ])
    db.flush()
    return len(new)


# ---------- products ----------


def _money(x: float) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _products(db: Session, frame: pd.DataFrame, a: Analysis) -> None:
    rows = Rows(frame.index)
    r = Reader(frame, a.mapping, _labels(a.fields), rows)
    sku = r.text("sku", required=True, max_len=64)
    name = r.text("name", required=True, max_len=255)
    price = r.number("unit_price", required=True, minimum=0, maximum=9_999_999_999,
                     minimum_message="The selling price can't be negative.")
    stock = r.number("current_stock", required=True, minimum=0, maximum=2_000_000_000, whole=True,
                     minimum_message="Current stock can't be negative.")
    cost = r.number("unit_cost", minimum=0, maximum=9_999_999_999, minimum_message="The purchase cost can't be negative.")
    category = r.text("category", max_len=100)
    supplier = r.text("supplier", max_len=200)

    key = _casefold(sku)
    rows.error(key.notna() & key.duplicated(keep="first"), "duplicate_in_file",
               "The same SKU appears earlier in the file.", r.column("sku"))
    existing = {s.casefold() for s in db.scalars(select(Product.sku))}
    rows.skip(key.isin(existing), "exists",
              "A product with this SKU exists already; it is kept as it is (stock unchanged).", r.column("sku"))

    estimated = cost.isna() & price.notna()
    cost = cost.where(~estimated, (price * ESTIMATED_COST_SHARE).round(2))
    rows.warn(estimated, "cost_estimated",
              f"No purchase cost: estimated as {ESTIMATED_COST_SHARE:.0%} of the price (marked synthetic).",
              r.column("unit_cost"))
    rows.warn(cost > price, "cost_above_price", "The purchase cost is above the selling price.", r.column("unit_cost"))

    suppliers: dict[str, int] = {}
    for sid, sname in db.execute(select(Supplier.id, Supplier.name).order_by(Supplier.id)).all():
        suppliers.setdefault(sname.casefold(), sid)
    supplier_id = _casefold(supplier).map(lambda k: suppliers.get(k) if k else None)
    unknown_supplier = supplier.notna() & supplier_id.isna()
    rows.warn(unknown_supplier, "unknown_supplier",
              supplier.map(lambda s: f"No supplier called '{s}': the product is imported without one."),
              r.column("supplier"))

    categories = {c.name.casefold(): c.id for c in db.scalars(select(Category))}
    new_categories: dict[str, str] = {}
    for c in category[rows.ok & category.notna()]:
        if c.casefold() not in categories:
            new_categories.setdefault(c.casefold(), c)

    a.frame = pd.DataFrame({
        "__row": frame["__row"], "sku": sku, "name": name, "unit_price": price, "current_stock": stock,
        "unit_cost": cost, "cost_estimated": estimated, "category": category, "supplier": supplier,
        "supplier_id": supplier_id,
    })
    a.rows = rows
    a.shown = ["sku", "name", "unit_price", "current_stock", "unit_cost", "category", "supplier"]
    ok = rows.ok
    a.totals.update({
        "stock_units": int(stock[ok].sum()) if ok.any() else 0,
        "stock_value": str(_money(float((stock[ok] * cost[ok]).sum()) if ok.any() else 0.0)),
        "estimated_costs": int((estimated & ok).sum()),
        "without_supplier": int((supplier_id.isna() & ok).sum()),
        "new_categories": sorted(new_categories.values(), key=str.casefold)[:50],
        "new_category_count": len(new_categories),
    })
    a.extra["categories"] = categories
    a.extra["new_categories"] = new_categories


def _write_products(db: Session, a: Analysis, user: User) -> int:
    new = a.importable
    categories: dict[str, int] = dict(a.extra["categories"])
    for k, label in a.extra["new_categories"].items():
        c = Category(name=label)
        db.add(c)
        db.flush()
        categories[k] = c.id
    products = []
    for r in new.itertuples():
        p = Product(
            sku=r.sku, name=r.name, unit_price=_money(r.unit_price), unit_cost=_money(r.unit_cost),
            category_id=categories.get(r.category.casefold()) if isinstance(r.category, str) else None,
            supplier_id=int(r.supplier_id) if _plain(r.supplier_id) is not None else None,
            current_stock=0, is_active=True, is_synthetic_cost=bool(r.cost_estimated),
        )
        products.append((p, int(r.current_stock)))
        db.add(p)
    db.flush()
    changes = [StockChange(product_id=p.id, change=qty, reason=MovementReason.INITIAL, user_id=user.id,
                           note="Opening stock (import)") for p, qty in products if qty > 0]
    if changes:
        inventory_service.apply_stock_changes(db, changes)
    return len(products)


# ---------- sales ----------


def _sales_text_frame(table: files.Table, opts: ImportOptions, a: Analysis) -> pd.DataFrame | None:
    """One row per sale line, text values: from a long file directly, from a wide file by reshaping."""
    frame, m = table.frame, a.mapping
    if a.layout == "long":
        def col(key):
            return frame[m[key]] if m.get(key) else pd.Series(None, index=frame.index, dtype=object)

        long = pd.DataFrame({"__row": frame["__row"], "__source_column": m["date"], "date": col("date"),
                             "sku": col("sku"), "quantity": col("quantity"), "unit_price": col("unit_price"),
                             "invoice_no": col("invoice_no"), "product_name": col("product_name")})
        detection = values.detect_format(long["date"])
        source = m["date"]
    else:
        date_cols = wide.date_columns(table.columns, {c for c in m.values() if c})
        if not date_cols:
            a.blocking.append({"code": "no_date_columns",
                               "message": "No column header reads as a date. In the wide layout every date has its "
                                          "own column (e.g. 2025-04-01).", "details": {}})
            return None
        detection = wide.detect_header_format(date_cols)
        source = "headers"
    chosen = opts.date_format
    if chosen is not None and chosen not in values.FORMATS_BY_KEY:
        a.blocking.append({"code": "invalid_date_format", "message": f"Unknown date format '{chosen}'.", "details": {}})
        return None
    fmt = chosen or detection.format
    options = values.date_format_options()
    by_key = {o["key"]: o for o in options}
    a.date = {"source": source, "status": "chosen" if chosen else detection.status, "format": fmt,
              "candidates": [by_key[k] for k in detection.candidates if k in by_key]}
    if fmt is None:
        if detection.status == "ambiguous":
            labels = " or ".join(by_key[k]["label"] for k in detection.candidates)
            a.blocking.append({"code": "ambiguous_dates",
                               "message": f"The dates could be read as {labels}. Choose the format: nothing is "
                                          "imported on a guess.",
                               "details": {"candidates": detection.candidates}})
        else:
            a.blocking.append({"code": "unreadable_dates",
                               "message": "The dates are in a format StockWise doesn't read. Use one of the formats "
                                          "listed (for example YYYY-MM-DD).", "details": {}})
        return None
    if detection.status == "partial" and not chosen:
        a.notices.append({"code": "some_dates_unreadable",
                          "message": f"Some dates don't match {by_key[fmt]['label']}; those rows are errors.",
                          "details": {}})
    if a.layout == "long":
        long["__parsed"] = values.parse_dates(long["date"], fmt)
        long["__has_time"] = long["date"].fillna("").str.contains(":")
        return long
    long = wide.reshape(frame, m, date_cols, fmt)
    long["invoice_no"] = None
    long["__parsed"] = pd.to_datetime(long["date"], format="%Y-%m-%d", errors="coerce")
    long["__has_time"] = False
    a.notices.append({"code": "wide_layout",
                      "message": "Wide files have no invoice numbers or times: market basket analysis ignores these "
                                 "sales, and each day's sales are placed at midday.", "details": {}})
    return long


def _sales(db: Session, table: files.Table, opts: ImportOptions, a: Analysis) -> None:
    long = _sales_text_frame(table, opts, a)
    if long is None:
        return
    max_rows = limits(Kind.SALES)[1]
    if len(long) > max_rows:
        a.blocking.append({"code": "too_many_rows",
                           "message": f"The file holds more than {max_rows:,} sale lines.", "details": {}})
        return
    long = long.reset_index(drop=True)
    rows = Rows(long.index)
    m = a.mapping
    keys = ("date", "sku", "quantity", "unit_price", "invoice_no", "product_name")
    # The reshaped frame has one column per field; messages name the file's columns.
    display = {k: m.get(k) for k in keys}
    if a.layout == "wide":
        display["quantity"] = None  # quantities come from the date columns (named per row)
    r = Reader(long, {k: k for k in keys}, _labels(fields_for(Kind.SALES)), rows, display)

    date_col = m.get("date") if a.layout == "long" else None
    rows.error(long["date"].isna(), "missing_value", "Date is empty.", date_col)
    rows.error(long["date"].notna() & long["__parsed"].isna(), "invalid_date",
               long["date"].map(lambda v: f"'{v}' doesn't match the date format {a.date['format']}."), date_col)
    sku = r.text("sku", required=True, max_len=64)
    quantity = r.number("quantity", required=True, whole=True)
    price_required = a.layout == "long"
    price = r.number("unit_price", required=price_required)
    invoice = r.text("invoice_no", max_len=32) if a.layout == "long" else pd.Series(None, index=long.index, dtype=object)
    name = r.text("product_name", max_len=255)

    zone = business.current().zone
    local = long["__parsed"].where(long["__has_time"], long["__parsed"] + pd.Timedelta(hours=DATE_ONLY_HOUR))
    sold_at = local.dt.tz_localize(zone, ambiguous="NaT", nonexistent="shift_forward")
    now = pd.Timestamp(clock_service.get_now(db))
    # A date without a time on today: placed at "now" rather than midday, which may not have come yet.
    today_no_time = ~long["__has_time"] & (long["__parsed"].dt.date == clock_service.get_today(db)) & (sold_at > now)
    sold_at = sold_at.where(~today_no_time, now)
    rows.error(sold_at > now, "future_date", "Dated after now: only past sales can be imported.", date_col)

    # The dataset cleaning functions, on the dataset's column names.
    df = pd.DataFrame({
        "invoice": invoice.astype("string"), "stock_code": sku.astype("string").str.upper(),
        "description": name.astype("string"), "quantity": quantity.round().astype("Int64"),
        "invoice_date": sold_at, "price": price, "customer_id": pd.Series(pd.NA, index=long.index, dtype="string"),
        "country": pd.Series(pd.NA, index=long.index, dtype="string"),
    })
    rows.skip(cleaning.non_positive_quantity_mask(df), "non_positive_quantity",
              "Quantity zero or below (a return or correction): skipped.", m.get("quantity"))
    rows.error(cleaning.invalid_price_mask(df), "invalid_price", "The price must be at least 0.01.", m.get("unit_price"))
    if opts.apply_dataset_rules:
        rows.skip(cleaning.cancelled_mask(df), "cancelled_invoice",
                  "Cancellation line (invoice number starts with 'C').", m.get("invoice_no"))
        rows.skip(cleaning.non_product_mask(df), "non_product_code",
                  "Not a product (postage, fee, discount, ...), by the dataset rules.", m.get("sku"))
    if m.get("invoice_no") and a.layout == "long":
        dup = cleaning.duplicate_mask(df[cleaning.DUPLICATE_KEY[:6]].where(rows.ok))
        rows.skip(dup & df["invoice"].notna(), "duplicate_line", "Exact duplicate of an earlier line in the file.",
                  m.get("invoice_no"))

    products = {p.sku.casefold(): p for p in db.scalars(select(Product))}
    key = _casefold(sku)
    product = key.map(lambda k: products.get(k) if k else None)
    known = product.notna()
    rows.skip(known & product.map(lambda p: p is not None and not p.is_active), "inactive_product",
              "The product is inactive.", m.get("sku"))
    # Price: the file's, or (wide files) the product's selling price.
    list_price = product.map(lambda p: float(p.unit_price) if p is not None else None).astype("float64")
    price = price.where(price.notna(), list_price)
    unknown = key.notna() & ~known
    unknown_ok = unknown & rows.ok
    new_price = price[unknown_ok].groupby(key[unknown_ok]).median()
    price = price.where(~unknown | price.notna(), key.map(new_price))
    no_price = unknown_ok & price.isna()
    known_ok = known & rows.ok
    if_create = int(known_ok.sum() + (unknown_ok & ~no_price).sum())
    if opts.unknown_skus == "create":
        rows.error(no_price, "no_price", "No price for a new product: add a price column.", m.get("unit_price"))
        rows.warn(unknown, "creates_product", "A new product is created for this SKU (stock 0, cost estimated).",
                  m.get("sku"))
    else:
        rows.skip(unknown, "unknown_sku", "No product with this SKU (choose 'create' to add it).", m.get("sku"))

    a.frame = pd.DataFrame({
        "__row": long["__row"], "__source_column": long["__source_column"], "date": sold_at, "sku": sku,
        "product_id": product.map(lambda p: p.id if p is not None else None), "quantity": quantity,
        "unit_price": price.round(2), "invoice_no": invoice, "product_name": name,
    })
    a.rows = rows
    _skip_already_imported(db, a)
    ok = rows.ok
    imp = a.frame[ok]
    new_skus = key[ok & unknown]
    first_names = {}
    for k, s, n in zip(key[ok & unknown], sku[ok & unknown], name[ok & unknown]):
        first_names.setdefault(k, (s, n if isinstance(n, str) else None))
    a.extra["new_products"] = {k: {"sku": s, "name": n or s, "price": float(new_price.get(k, 0) or 0)}
                               for k, (s, n) in first_names.items()}
    days = imp["date"].dt.tz_convert(zone).dt.date if len(imp) else pd.Series([], dtype=object)
    a.shown = ["date", "sku", "quantity", "unit_price", "invoice_no", "product_name"]
    a.totals.update({
        "source_rows": len(table.frame),
        "first_day": days.min().isoformat() if len(imp) else None,
        "last_day": days.max().isoformat() if len(imp) else None,
        "products": int(key[ok].nunique()),
        "units": int(imp["quantity"].sum()) if len(imp) else 0,
        "revenue": str(_money(float((imp["quantity"] * imp["unit_price"]).sum())) if len(imp) else Decimal("0.00")),
        "without_invoice": int(imp["invoice_no"].isna().sum()) if len(imp) else 0,
        "unknown_skus": int(key[unknown].nunique()),
        "unknown_sku_rows": int(unknown.sum()),
        "rows_if_skipping_unknown": int(known_ok.sum()),
        "rows_if_creating_unknown": if_create,
        "new_products": int(new_skus.nunique()),
    })


def _skip_already_imported(db: Session, a: Analysis) -> None:
    """Refuse lines already in the sales table (same product, time, quantity and invoice)."""
    rows, frame = a.rows, a.frame
    cand = frame[rows.ok & frame["product_id"].notna()]
    if cand.empty:
        return
    ids = sorted({int(i) for i in cand["product_id"]})
    lo, hi = cand["date"].min(), cand["date"].max()
    existing = db.execute(text(
        "SELECT product_id, sold_at, quantity, coalesce(invoice_no, '') AS inv FROM sales "
        "WHERE product_id = ANY(:ids) AND sold_at >= :lo AND sold_at <= :hi"
    ), {"ids": ids, "lo": lo.to_pydatetime(), "hi": hi.to_pydatetime()}).all()
    if not existing:
        return
    have = {(int(p), pd.Timestamp(t).tz_convert("UTC").value, int(q), inv) for p, t, q, inv in existing}
    keys = pd.Series([
        (int(p), t.tz_convert("UTC").value, int(q), i if isinstance(i, str) else "")
        for p, t, q, i in zip(cand["product_id"], cand["date"], cand["quantity"], cand["invoice_no"])
    ], index=cand.index)
    dup = keys.map(lambda k: k in have).reindex(frame.index, fill_value=False)
    rows.skip(dup, "already_imported", "Already in the sales history (imported before).", a.mapping.get("sku"))


def _copy_sales(db: Session, frame: pd.DataFrame, user: User | None) -> int:
    out = pd.DataFrame({
        "product_id": frame["product_id"].astype("int64"),
        "quantity": frame["quantity"].astype("int64"),
        "unit_price": frame["unit_price"].map(lambda x: f"{x:.2f}"),
        "invoice_no": frame["invoice_no"],
        "sold_at": frame["date"].dt.tz_convert("UTC").dt.strftime("%Y-%m-%d %H:%M:%S+00:00"),
        "source": SaleSource.IMPORTED.value,
        "user_id": user.id if user else None,
    })
    cursor = db.connection().connection.driver_connection.cursor()
    sql = f"COPY sales ({', '.join(out.columns)}) FROM STDIN WITH (FORMAT csv)"
    with cursor.copy(sql) as copy:
        for start in range(0, len(out), COPY_CHUNK_ROWS):
            buf = io.StringIO()
            out.iloc[start:start + COPY_CHUNK_ROWS].to_csv(buf, index=False, header=False)
            copy.write(buf.getvalue())
    return len(out)


def _write_sales(db: Session, a: Analysis, user: User | None) -> int:
    imp = a.importable.copy()
    created: dict[str, int] = {}
    for k, info in a.extra.get("new_products", {}).items():
        price = info["price"]
        p = Product(sku=info["sku"], name=info["name"][:255], unit_price=_money(price),
                    unit_cost=_money(price * ESTIMATED_COST_SHARE), current_stock=0, is_active=True,
                    is_synthetic_cost=True)
        db.add(p)
        db.flush()
        created[k] = p.id
    if created:
        missing = imp["product_id"].isna()
        imp.loc[missing, "product_id"] = _casefold(imp.loc[missing, "sku"]).map(created)
    db.flush()
    n = _copy_sales(db, imp, user)
    calendar_service.rebuild_store_days(db)
    a.totals["created_products"] = len(created)
    return n


# ---------- preview and confirm ----------


def _issues(a: Analysis, status: str | None, warnings: bool = False) -> list[dict]:
    rows = a.rows
    if rows is None:
        return []
    if warnings:
        mask = rows.ok & rows.wcode.notna()
        code, msg, col = rows.wcode, rows.warning, rows.wcolumn
    else:
        mask = rows.status == status
        code, msg, col = rows.code, rows.message, rows.column
    idx = mask[mask].index[:MAX_ISSUES_SHOWN]
    wide_layout = "__source_column" in a.frame.columns and a.layout == "wide"

    def column(i) -> str | None:
        named = _plain(col[i])
        return named if named is not None or not wide_layout else _plain(a.frame.at[i, "__source_column"])

    return [{"row": int(a.frame.at[i, "__row"]), "column": column(i), "code": code[i], "message": _plain(msg[i])}
            for i in idx]


def _counts(a: Analysis) -> dict[str, dict[str, int]]:
    rows = a.rows
    if rows is None:
        return {"errors": {}, "skipped": {}, "warnings": {}}

    def vc(s: pd.Series) -> dict[str, int]:
        return {str(k): int(v) for k, v in s.value_counts().items()}

    return {"errors": vc(rows.code[rows.status == "error"]), "skipped": vc(rows.code[rows.status == "skip"]),
            "warnings": vc(rows.wcode[rows.ok & rows.wcode.notna()])}


def _preview_rows(a: Analysis) -> list[dict]:
    if a.rows is None:
        return []
    out = []
    for i in a.frame.index[:PREVIEW_ROWS]:
        vals = {k: _plain(a.frame.at[i, k]) for k in a.shown}
        out.append({"row": int(a.frame.at[i, "__row"]), "status": a.rows.status[i], "values": vals,
                    "message": _plain(a.rows.message[i]), "warning": _plain(a.rows.warning[i])})
    return out


def _view(a: Analysis) -> dict:
    mapped = {c for c in a.mapping.values() if c}
    if a.kind is Kind.SALES and a.layout == "wide":
        mapped |= set(wide.date_columns(a.table.columns, mapped))
    return {
        "kind": a.kind.value, "file_type": a.table.file_type, "sheets": a.table.sheets, "sheet": a.table.sheet,
        "columns": a.table.columns, "layout": a.layout, "mapping": a.mapping, "fields": _field_info(a.fields),
        "ignored_columns": [c for c in a.table.columns if c not in mapped],
        "blocking": a.blocking, "notices": a.notices, "date": a.date, "date_formats": values.date_format_options(),
        "can_confirm": a.can_confirm, "totals": a.totals, "counts": _counts(a), "rows": _preview_rows(a),
        "errors": _issues(a, "error"), "skipped": _issues(a, "skip"), "warnings": _issues(a, None, warnings=True),
        "currency": business.currency(),
    }


def preview(db: Session, kind: Kind, content: bytes, filename: str | None, opts: ImportOptions) -> dict:
    require_live(db)
    a = analyse(db, kind, read(kind, content, filename, opts.sheet), opts)
    db.rollback()  # read only
    return _view(a)


def _require_confirmable(a: Analysis) -> None:
    if a.blocking:
        raise BadRequestError(a.blocking[0]["message"], code=a.blocking[0]["code"], details={"blocking": a.blocking})
    if not a.can_confirm:
        raise BadRequestError("No row can be imported.", code="nothing_to_import", details={"totals": a.totals})


def _result(a: Analysis, imported: int) -> dict:
    t = a.totals
    noun = {"suppliers": "supplier", "products": "product", "sales": "sale line"}[a.kind.value]
    message = f"Imported {imported:,} {noun}{'' if imported == 1 else 's'}"
    if t.get("skipped") or t.get("errors"):
        message += f"; {t.get('skipped', 0):,} skipped and {t.get('errors', 0):,} with errors were left out"
    return {"kind": a.kind.value, "imported": imported, "skipped": t.get("skipped", 0), "errors": t.get("errors", 0),
            "warnings": t.get("warnings", 0), "totals": t, "counts": _counts(a), "message": message + ".",
            "currency": business.currency()}


def confirm(db: Session, kind: Kind, content: bytes, filename: str | None, opts: ImportOptions, user: User) -> dict:
    """Suppliers and products: check again and write, all or nothing. Commits."""
    if kind is Kind.SALES:
        raise BadRequestError("Sales history is imported by a job: use the sales confirm endpoint.", code="use_job")
    require_live(db)
    clock_service.require_clock_idle(db)
    a = analyse(db, kind, read(kind, content, filename, opts.sheet), opts)
    _require_confirmable(a)
    try:
        imported = _write_suppliers(db, a) if kind is Kind.SUPPLIERS else _write_products(db, a, user)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _result(a, imported)


def start_sales_import(db: Session, content: bytes, filename: str | None, opts: ImportOptions,
                       user: User) -> tuple[OnboardingUpload, Any]:
    """Check the file now (so the user hears about problems at once), store it and
    queue the job that writes it. Commits."""
    require_live(db)
    clock_service.require_clock_idle(db)
    a = analyse(db, Kind.SALES, read(Kind.SALES, content, filename, opts.sheet), opts)
    _require_confirmable(a)
    upload = OnboardingUpload(kind=Kind.SALES.value, filename=(filename or "")[:255] or None, content=content,
                              options=opts.model_dump(), status="PENDING", created_by=user.id)
    db.add(upload)
    db.flush()
    upload_id = upload.id
    job = job_service.enqueue(db, SALES_JOB, {"upload_id": upload_id}, user)  # commits
    db.execute(text("UPDATE onboarding_uploads SET job_id = :j WHERE id = :u"), {"j": job.id, "u": upload_id})
    db.commit()
    return db.get(OnboardingUpload, upload_id), job


def _finish_upload(db: Session, upload_id: int, status: str, report: dict) -> None:
    db.execute(text(
        "UPDATE onboarding_uploads SET status = :s, report = CAST(:r AS jsonb), content = NULL, finished_at = now() "
        "WHERE id = :u"), {"s": status, "r": json.dumps(report, default=str), "u": upload_id})


def run_sales_import(db: Session, upload_id: int, progress=None) -> dict:
    """The job: read the stored file, check every line again and write them all, or nothing."""
    upload = db.get(OnboardingUpload, upload_id)
    if upload is None:
        raise NotFoundError("Upload not found.", code="upload_not_found")
    if upload.status != "PENDING" or upload.content is None:
        raise ConflictError("This upload was already processed.", code="upload_processed")
    user = db.get(User, upload.created_by) if upload.created_by else None
    opts = ImportOptions(**upload.options)
    try:
        if progress:
            progress(0, 3, "Reading the file")
        a = analyse(db, Kind.SALES, read(Kind.SALES, upload.content, upload.filename, opts.sheet), opts)
        _require_confirmable(a)
        if progress:
            progress(1, 3, f"Writing {a.totals['to_import']:,} sale lines")
        imported = _write_sales(db, a, user)
        if progress:
            progress(2, 3, "Rebuilding the trading calendar")
        report = _result(a, imported)
        _finish_upload(db, upload_id, "IMPORTED", report)
        db.commit()
        return report
    except Exception as exc:
        db.rollback()
        message = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
        _finish_upload(db, upload_id, "FAILED", {"error": message})
        db.commit()
        raise


# ---------- templates ----------


def template_files() -> list[dict]:
    return [{"name": name, "filename": f"stockwise_{name}_template.csv", "description": templates.DESCRIPTIONS[name],
             "content": templates.render(name)} for name in templates.TEMPLATES]


def recent_uploads(db: Session, limit: int = 5) -> list[OnboardingUpload]:
    return list(db.scalars(select(OnboardingUpload).order_by(OnboardingUpload.id.desc()).limit(limit)))


def get_upload(db: Session, upload_id: int) -> OnboardingUpload:
    upload = db.get(OnboardingUpload, upload_id)
    if upload is None:
        raise NotFoundError("Upload not found.", code="upload_not_found")
    return upload




# ---------- the wizard: status and "Evaluate on my data" ----------


def _step(key: str, title: str, state: str, summary: str) -> dict:
    return {"key": key, "title": title, "state": state, "summary": summary}


def status(db: Session) -> dict:
    """Each wizard step's state, from the data (nothing is stored about the wizard)."""
    from app.services import backtest_service, readiness_service

    state = clock_service.ensure_state(db)
    live = clock_service.is_live(db)
    today = clock_service.get_today(db)
    counts = dict(db.execute(text(
        "SELECT (SELECT count(*) FROM suppliers) AS suppliers, "
        "(SELECT count(*) FROM products WHERE is_active) AS products, "
        "(SELECT count(*) FROM products WHERE is_active AND supplier_id IS NULL) AS products_without_supplier, "
        "(SELECT count(*) FROM products WHERE is_active AND is_synthetic_cost) AS products_estimated_cost, "
        "(SELECT count(*) FROM sales) AS sales"
    )).mappings().one())
    latest = None
    if live:
        run = db.scalar(select(BacktestRun).order_by(BacktestRun.id.desc()).limit(1))
        if run is not None:
            latest = backtest_service.summary_view(db, run)
    if not live:
        steps = [_step(k, t, "blocked", "Switch to live mode in Settings first.") for k, t in STEP_TITLES]
        return {"mode": state.mode.value, "setup_complete": state.setup_complete, "today": today,
                "currency": business.currency(), "steps": steps, "counts": counts, "latest_backtest": None,
                "recent_uploads": []}

    ready = readiness_service.summary(db)
    counts.update({"history_first_day": ready["history_first_day"], "history_last_day": ready["history_last_day"],
                   "history_days": ready["history_days"], "by_readiness": ready["by_readiness"]})
    s, p, n = counts["suppliers"], counts["products"], counts["sales"]
    steps = [
        _step("suppliers", "Suppliers", "done" if s else ("warning" if p else "todo"),
              f"{s:,} supplier(s)." if s else "None yet. Recommended: lead times drive reorder suggestions."),
        _step("products", "Products", "done" if p and not counts["products_without_supplier"] else ("warning" if p else "todo"),
              (f"{p:,} active product(s)" + (f"; {counts['products_without_supplier']:,} without a supplier"
                                             if counts["products_without_supplier"] else "")
               + (f"; {counts['products_estimated_cost']:,} with an estimated cost" if counts["products_estimated_cost"]
                  else "") + ".") if p else "None yet. Required before going live."),
        _step("sales", "Sales history", "done" if n else "optional",
              f"{n:,} sale line(s), {ready['history_first_day']} to {ready['history_last_day']}." if n
              else "None yet. Optional, but forecasts need about 90 days of history."),
        _step("readiness", "Readiness check", ("warning" if ready["by_readiness"]["short"] or ready["by_readiness"]["none"]
                                              else "done") if p else "blocked",
              (f"{ready['by_readiness']['seasonal'] + ready['by_readiness']['basic']:,} product(s) with 90+ days of "
               f"history, {ready['by_readiness']['short']:,} shorter, {ready['by_readiness']['none']:,} without sales.")
              if p else "Import products first."),
        _step("evaluate", "Evaluate on my data",
              ("done" if latest and latest["status"] == "SUCCEEDED" else "optional") if ready["evaluation_possible"]
              else "blocked",
              (f"Latest run #{latest['id']}: {latest['status'].lower()}." if latest else
               "Compare the three ordering strategies on your history.") if ready["evaluation_possible"]
              else f"Needs {ready['evaluation_min_days']} days of sales history ({ready['history_days']} so far)."),
        _step("go_live", "Go live", "done" if state.setup_complete else ("todo" if p else "blocked"),
              "Live: forecasts, recommendations and alerts refresh every night." if state.setup_complete
              else ("Start forecasts, recommendations and the nightly refresh." if p else "Import products first.")),
    ]
    return {"mode": state.mode.value, "setup_complete": state.setup_complete, "today": today,
            "currency": business.currency(), "steps": steps, "counts": counts, "latest_backtest": latest,
            "recent_uploads": recent_uploads(db)}


STEP_TITLES = (("suppliers", "Suppliers"), ("products", "Products"), ("sales", "Sales history"),
               ("readiness", "Readiness check"), ("evaluate", "Evaluate on my data"), ("go_live", "Go live"))


def evaluate(db: Session, user: User, retrain_every_days: int = 28) -> dict:
    """Backtest the three strategies on the business's own history: choose the
    forecast products as Go live would, then queue a backtest with the default
    periods (the first 60% of the history to tune, the rest, up to yesterday, to test)."""
    from app.schemas.backtest import BacktestCreate
    from app.services import backtest_service, forecast_service, readiness_service

    require_live(db)
    ready = readiness_service.summary(db)
    if ready["history_days"] < ready["evaluation_min_days"]:
        raise BadRequestError(
            f"An evaluation needs {ready['evaluation_min_days']} days of sales history; there are "
            f"{ready['history_days']}. Import more history, or come back later.", code="not_enough_history",
            details={"history_days": ready["history_days"], "required": ready["evaluation_min_days"]})
    ids = forecast_service.select_live_forecast_products(db)
    db.commit()
    if not ids:
        raise BadRequestError(f"No product has {readiness_service.FORECAST_MIN_DAYS} days of history yet.",
                              code="no_forecast_products")
    run, job = backtest_service.start(db, BacktestCreate(retrain_every_days=retrain_every_days), user)
    return {"run": backtest_service.summary_view(db, run), "job": job, "forecast_products": len(ids)}
