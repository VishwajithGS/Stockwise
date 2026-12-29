"""Onboarding (live mode part 2): file imports, the data readiness check and the
wizard's status. Files are sent as multipart form data with the options as a
JSON string field; the browser keeps the file and sends it again for each step
(inspect -> preview -> confirm), so nothing is stored before confirm."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.backtest import BacktestStarted
from app.schemas.common import Page
from app.schemas.job import JobRead

ImportKind = Literal["suppliers", "products", "sales"]


class ImportOptions(BaseModel):
    """How to read the file. Missing values take the suggestions shown by inspect."""

    model_config = ConfigDict(extra="forbid")

    mapping: dict[str, str | None] | None = Field(
        None, description="Field key -> column header (None: not in the file). Missing: the suggested mapping.")
    sheet: str | None = Field(None, description="Excel sheet (default: the first).")
    layout: Literal["long", "wide"] = Field(
        "long", description="Sales only. long: one row per sale line; wide: one row per product, one column per date.")
    date_format: str | None = Field(
        None, description="The date format to use (a key from date_formats). Required when the dates are ambiguous.")
    unknown_skus: Literal["skip", "create"] = Field(
        "skip", description="Sales only: skip rows whose SKU isn't a product, or create those products.")
    apply_dataset_rules: bool = Field(
        False, description="Sales only: also skip lines whose invoice starts with 'C' (cancellations) and "
                           "non-product codes, as for the Online Retail II dataset.")


class FieldInfo(BaseModel):
    key: str
    label: str
    need: Literal["required", "recommended", "optional"]
    description: str
    example: str


class DateFormatOption(BaseModel):
    key: str
    label: str
    example: str


class InspectResult(BaseModel):
    kind: ImportKind
    file_type: Literal["csv", "xlsx"]
    sheets: list[str]
    sheet: str | None
    columns: list[str]
    rows: int
    sample: list[dict[str, Any]] = Field(description="The first rows as text, by column.")
    fields: list[FieldInfo]
    suggested_mapping: dict[str, str | None]
    suggested_layout: Literal["long", "wide"]
    wide_fields: list[FieldInfo] = Field(description="Sales only: the fields of the wide layout.")
    wide_suggested_mapping: dict[str, str | None]
    date_formats: list[DateFormatOption]
    max_rows: int
    max_bytes: int


class Issue(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class DateInfo(BaseModel):
    source: str = Field(description="The column read for dates, or 'headers' in the wide layout.")
    status: Literal["ok", "ambiguous", "partial", "unreadable", "chosen"]
    format: str | None
    candidates: list[DateFormatOption]


class RowIssue(BaseModel):
    row: int = Field(description="Row number in the file (the header is row 1).")
    column: str | None = None
    code: str
    message: str


class PreviewRow(BaseModel):
    row: int
    status: Literal["import", "skip", "error"]
    values: dict[str, Any]
    message: str | None = None
    warning: str | None = None


class PreviewResult(BaseModel):
    kind: ImportKind
    file_type: Literal["csv", "xlsx"]
    sheets: list[str]
    sheet: str | None
    columns: list[str]
    layout: Literal["long", "wide"]
    mapping: dict[str, str | None]
    fields: list[FieldInfo]
    ignored_columns: list[str]
    blocking: list[Issue] = Field(description="Problems that stop the import (nothing can be confirmed).")
    notices: list[Issue] = Field(description="File-level warnings, e.g. a recommended column is missing.")
    date: DateInfo | None
    date_formats: list[DateFormatOption]
    can_confirm: bool
    totals: dict[str, Any]
    counts: dict[str, dict[str, int]] = Field(description="errors / skipped / warnings by code.")
    rows: list[PreviewRow] = Field(description="The first rows as they will be imported.")
    errors: list[RowIssue]
    skipped: list[RowIssue]
    warnings: list[RowIssue]
    currency: str


class ImportResult(BaseModel):
    kind: ImportKind
    imported: int
    skipped: int
    errors: int
    warnings: int
    totals: dict[str, Any]
    counts: dict[str, dict[str, int]]
    message: str
    currency: str


class SalesImportStarted(BaseModel):
    upload_id: int
    job: JobRead
    message: str


class UploadRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: ImportKind
    filename: str | None
    status: Literal["PENDING", "IMPORTED", "FAILED"]
    report: dict[str, Any] | None
    job_id: int | None


class TemplateFile(BaseModel):
    name: str
    filename: str
    description: str
    content: str = Field(description="CSV text (UTF-8).")


class TemplateList(BaseModel):
    items: list[TemplateFile]


# ---------- readiness ----------

Readiness = Literal["none", "short", "basic", "seasonal"]


class ReadinessProduct(BaseModel):
    id: int
    sku: str
    name: str
    first_sale: date | None
    last_sale: date | None
    history_days: int = Field(description="Days from the first recorded sale to today.")
    sale_days: int = Field(description="Days with at least one sale.")
    units: int
    readiness: Readiness
    is_forecast_product: bool
    forecast_method: str


class ReadinessSummary(BaseModel):
    today: date
    products: int
    by_readiness: dict[str, int]
    history_first_day: date | None
    history_last_day: date | None
    history_days: int
    sales_lines: int
    lines_without_invoice: int
    evaluation_possible: bool
    evaluation_min_days: int
    thresholds: dict[str, int]
    messages: list[str]


class ReadinessRead(BaseModel):
    summary: ReadinessSummary
    products: Page[ReadinessProduct]


# ---------- the wizard ----------


class StepStatus(BaseModel):
    key: Literal["suppliers", "products", "sales", "readiness", "evaluate", "go_live"]
    title: str
    state: Literal["todo", "done", "optional", "warning", "blocked"]
    summary: str


class OnboardingStatus(BaseModel):
    mode: Literal["SIMULATION", "LIVE"]
    setup_complete: bool
    today: date
    currency: str
    steps: list[StepStatus]
    counts: dict[str, Any]
    latest_backtest: dict[str, Any] | None
    recent_uploads: list[UploadRead]


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retrain_every_days: Literal[7, 28] = Field(28, description="28 (quicker) by default for a first look.")


class EvaluateStarted(BacktestStarted):
    forecast_products: int
