"""Cleaning rules for Online Retail II sales lines.

Every rule is a pure function on a DataFrame with the normalised columns from
loading.normalise_raw (invoice, stock_code, description, quantity, invoice_date,
price, customer_id, country, and optionally source_sheet). clean_sales() runs the
rules in a fixed order and attributes each removed row to the FIRST rule that
removes it, so the per-rule counts in the report add up to the total removed.

The same functions are reused for CSV sales imports (Phase 2b).
"""

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from app.data.config import (
    NON_PRODUCT_DESCRIPTION_PATTERN,
    OUTLIER_MIN_QUANTITY,
    OUTLIER_MULTIPLIER,
    OUTLIER_PERCENTILE,
    PRODUCT_CODE_PATTERN,
)

REQUIRED_FIELDS = ["invoice", "stock_code", "quantity", "invoice_date", "price"]
MIN_PRICE = 0.01  # smallest amount representable in Numeric(12,2)

RULE_DESCRIPTIONS = {
    "overlapping_sheets": (
        "Invoices that appear in both workbook sheets (the sheets overlap in early "
        "December 2010); the copy in the later sheet is dropped."
    ),
    "missing_fields": "Lines missing an invoice, stock code, quantity, date or price.",
    "cancelled_invoices": "Cancellation lines (invoice number starts with 'C').",
    "non_product_codes": (
        "Fees, postage, manual entries, bank charges, discounts, samples, adjustments, "
        "vouchers and test lines: stock code not matching 5 digits + up to 2 letters, "
        "or a description naming one of these."
    ),
    "non_positive_quantity": "Quantity zero or negative (returns, damages, write-offs).",
    "invalid_price": "Unit price below GBP 0.01 (zero, negative or rounding artefacts).",
    "duplicate_lines": "Exact duplicate lines (every field identical); the first copy is kept.",
    "cancelled_originals": (
        "Original lines later cancelled in full: same customer, stock code and quantity "
        "as a later cancellation line. Each cancellation removes at most one original."
    ),
}


# ---------- individual rules (each returns a boolean mask of rows to REMOVE) ----------


def overlapping_sheets_mask(df: pd.DataFrame) -> pd.Series:
    """Rows of a later sheet whose invoice already appears in an earlier sheet."""
    if "source_sheet" not in df.columns or df["source_sheet"].nunique(dropna=True) < 2:
        return pd.Series(False, index=df.index)
    sheets = list(dict.fromkeys(df["source_sheet"].dropna()))  # order of appearance
    remove = pd.Series(False, index=df.index)
    seen: set[str] = set()
    for sheet in sheets:
        in_sheet = df["source_sheet"] == sheet
        invoices = df.loc[in_sheet, "invoice"]
        remove |= in_sheet & invoices.isin(seen).reindex(df.index, fill_value=False)
        seen.update(invoices.dropna().unique())
    return remove


def missing_fields_mask(df: pd.DataFrame) -> pd.Series:
    mask = df[REQUIRED_FIELDS].isna().any(axis=1)
    for col in ("invoice", "stock_code"):
        mask |= df[col].fillna("").str.strip() == ""
    return mask


def cancelled_mask(df: pd.DataFrame) -> pd.Series:
    return df["invoice"].str.upper().str.startswith("C").fillna(False).astype(bool)


def non_product_mask(df: pd.DataFrame) -> pd.Series:
    bad_code = ~df["stock_code"].str.upper().str.match(PRODUCT_CODE_PATTERN).fillna(False)
    bad_desc = (
        df["description"]
        .fillna("")
        .str.upper()
        .str.contains(NON_PRODUCT_DESCRIPTION_PATTERN, regex=True)
        .fillna(False)
    )
    return (bad_code | bad_desc).astype(bool)


def non_positive_quantity_mask(df: pd.DataFrame) -> pd.Series:
    return (df["quantity"] <= 0).fillna(False).astype(bool)


def invalid_price_mask(df: pd.DataFrame) -> pd.Series:
    return (df["price"] < MIN_PRICE).fillna(False).astype(bool)


DUPLICATE_KEY = [
    "invoice",
    "stock_code",
    "description",
    "quantity",
    "invoice_date",
    "price",
    "customer_id",
    "country",
]


def duplicate_mask(df: pd.DataFrame) -> pd.Series:
    return df.duplicated(subset=[c for c in DUPLICATE_KEY if c in df.columns], keep="first")


def cancelled_originals_mask(lines: pd.DataFrame, cancellations: pd.DataFrame) -> pd.Series:
    """Positive lines fully cancelled later by the same customer.

    A cancellation (quantity -q) matches an original line with the same customer,
    stock code and quantity q dated at or before it. Matching is one-to-one: each
    cancellation removes the most recent unmatched original before it. Lines
    without a customer id are never matched (there is nothing to link them by),
    and partial cancellations are not matched.
    """
    remove = pd.Series(False, index=lines.index)
    if cancellations.empty or lines.empty:
        return remove

    canc = cancellations.dropna(subset=["customer_id", "stock_code", "quantity", "invoice_date"])
    canc = canc[canc["quantity"] < 0]
    if canc.empty:
        return remove
    canc = canc.assign(qty=-canc["quantity"].astype("int64"))
    orig = lines.dropna(subset=["customer_id"])
    orig = orig.assign(qty=orig["quantity"].astype("int64"))

    keys = ["customer_id", "stock_code", "qty"]
    candidate_keys = canc[keys].drop_duplicates().merge(orig[keys].drop_duplicates(), on=keys)
    if candidate_keys.empty:
        return remove
    wanted = candidate_keys.set_index(keys).index
    orig = orig[orig.set_index(keys).index.isin(wanted)]
    canc = canc[canc.set_index(keys).index.isin(wanted)]

    orig_groups = {
        k: g.sort_values("invoice_date")
        for k, g in orig[keys + ["invoice_date"]].groupby(keys, sort=False)
    }
    matched: list[Any] = []
    for k, g in canc.sort_values("invoice_date").groupby(keys, sort=False):
        originals = orig_groups.get(k)
        if originals is None:
            continue
        available = list(zip(originals.index, originals["invoice_date"]))
        for cancel_date in g["invoice_date"]:
            # most recent unmatched original at or before the cancellation
            best = None
            for pos in range(len(available) - 1, -1, -1):
                if available[pos][1] <= cancel_date:
                    best = pos
                    break
            if best is not None:
                matched.append(available.pop(best)[0])
    remove.loc[matched] = True
    return remove


# ---------- outliers ----------


def outlier_thresholds(df: pd.DataFrame) -> pd.Series:
    """Per stock code: floor(max(multiplier x percentile line quantity, minimum))."""
    pct = df.groupby("stock_code")["quantity"].quantile(OUTLIER_PERCENTILE).astype("float64")
    return np.floor(np.maximum(pct * OUTLIER_MULTIPLIER, OUTLIER_MIN_QUANTITY))


def cap_outliers(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Cap extreme line quantities.

    A line is an outlier when quantity > outlier_thresholds() for its product; it is
    capped to that threshold. The original value is kept in original_quantity and
    was_capped is set. Returns (capped frame, frame of the capped lines).
    """
    df = df.copy()
    threshold = df["stock_code"].map(outlier_thresholds(df))
    is_outlier = (df["quantity"].astype("float64") > threshold).fillna(False).astype(bool)
    cap = threshold.astype("int64")

    df["original_quantity"] = pd.array([pd.NA] * len(df), dtype="Int64")
    df["was_capped"] = is_outlier
    df.loc[is_outlier, "original_quantity"] = df.loc[is_outlier, "quantity"]
    df.loc[is_outlier, "quantity"] = cap[is_outlier]

    capped = df.loc[is_outlier].assign(threshold=threshold[is_outlier])
    return df, capped


# ---------- descriptions ----------


def normalise_description(s: pd.Series) -> pd.Series:
    return s.fillna("").astype("string").str.upper().str.replace(r"\s+", " ", regex=True).str.strip()


def canonical_descriptions(df: pd.DataFrame) -> pd.Series:
    """One description per stock code: the most frequent normalised description,
    ties broken by the most recent use. Codes with no description get the code."""
    d = df.assign(desc=normalise_description(df["description"]))
    d = d[d["desc"] != ""]
    stats = (
        d.groupby(["stock_code", "desc"])
        .agg(n=("desc", "size"), last=("invoice_date", "max"))
        .reset_index()
        .sort_values(["stock_code", "n", "last"], ascending=[True, False, False])
    )
    canonical = stats.drop_duplicates("stock_code").set_index("stock_code")["desc"]
    codes = pd.Index(df["stock_code"].unique())
    return canonical.reindex(codes).fillna(pd.Series(codes, index=codes)).astype("string")


# ---------- pipeline ----------


@dataclass
class CleaningResult:
    clean: pd.DataFrame
    report: dict[str, Any] = field(default_factory=dict)


def _units(df: pd.DataFrame) -> int:
    q = df["quantity"].fillna(0)
    return int(q[q > 0].sum())


def run_removal_rules(
    df: pd.DataFrame, *, include_sheet_overlap: bool = True
) -> tuple[pd.DataFrame, list[tuple[str, pd.DataFrame]]]:
    """Apply the removal rules in order. Returns the remaining rows and, per rule,
    the rows it removed (each row is removed by the first rule it fails).

    The single place the rule order is defined: clean_sales() (dataset) and
    first_failing_rule() (CSV import) both use it.
    """
    removed: list[tuple[str, pd.DataFrame]] = []

    def apply(name: str, mask: pd.Series) -> pd.DataFrame:
        nonlocal df
        gone = df[mask]
        removed.append((name, gone))
        df = df[~mask]
        return gone

    if include_sheet_overlap:
        apply("overlapping_sheets", overlapping_sheets_mask(df))
    apply("missing_fields", missing_fields_mask(df))
    df = df.assign(quantity=df["quantity"].astype("int64"))
    cancellations = apply("cancelled_invoices", cancelled_mask(df))
    apply("non_product_codes", non_product_mask(df))
    apply("non_positive_quantity", non_positive_quantity_mask(df))
    apply("invalid_price", invalid_price_mask(df))
    apply("duplicate_lines", duplicate_mask(df))
    apply("cancelled_originals", cancelled_originals_mask(df, cancellations))
    return df, removed


def first_failing_rule(df: pd.DataFrame) -> pd.Series:
    """For each row, the name of the first removal rule it fails, or None if it
    passes them all. Used to explain skipped rows in CSV imports."""
    reasons = pd.Series([None] * len(df), index=df.index, dtype="object")
    _, removed = run_removal_rules(df, include_sheet_overlap=False)
    for name, rows in removed:
        reasons.loc[rows.index] = name
    return reasons


def clean_sales(raw: pd.DataFrame) -> CleaningResult:
    """Run every rule in order. Returns clean lines (with canonical descriptions,
    was_capped and original_quantity) and a JSON-serialisable report."""
    df, removed = run_removal_rules(raw.copy())
    rules: list[dict[str, Any]] = [
        {
            "rule": name,
            "description": RULE_DESCRIPTIONS[name],
            "rows_removed": int(len(rows)),
            "units_removed": _units(rows),
        }
        for name, rows in removed
    ]
    non_products = dict(removed)["non_product_codes"]

    df, capped = cap_outliers(df)

    canonical = canonical_descriptions(df)
    df = df.assign(description=df["stock_code"].map(canonical).astype("string"))
    df = df.sort_values(["invoice_date", "invoice", "stock_code"], kind="stable").reset_index(
        drop=True
    )

    excluded_codes = (
        non_products.assign(desc=normalise_description(non_products["description"]))
        .groupby("stock_code")
        .agg(
            rows=("stock_code", "size"),
            units=("quantity", lambda q: int(q[q > 0].sum())),
            description=("desc", lambda s: s.mode().iloc[0] if not s.mode().empty else ""),
        )
        .reset_index()
        .sort_values("rows", ascending=False)
    )

    report: dict[str, Any] = {
        "raw_rows": int(len(raw)),
        "raw_units": _units(raw),
        "clean_rows": int(len(df)),
        "clean_units": int(df["quantity"].sum()),
        "rows_removed": int(len(raw) - len(df)),
        "rules": rules,
        "outliers": {
            "rule": (
                f"A line is an outlier when quantity > max({OUTLIER_MULTIPLIER} x the "
                f"product's {OUTLIER_PERCENTILE:.0%} percentile line quantity, "
                f"{OUTLIER_MIN_QUANTITY}). It is capped (not removed) to that threshold."
            ),
            "percentile": OUTLIER_PERCENTILE,
            "multiplier": OUTLIER_MULTIPLIER,
            "min_quantity": OUTLIER_MIN_QUANTITY,
            "lines_capped": int(len(capped)),
            "units_removed_by_capping": int(
                (capped["original_quantity"].astype("int64") - capped["quantity"]).sum()
            )
            if len(capped)
            else 0,
            "lines": [
                {
                    "invoice": r.invoice,
                    "stock_code": r.stock_code,
                    "description": str(canonical.get(r.stock_code, "")),
                    "date": r.invoice_date.date().isoformat(),
                    "original_quantity": int(r.original_quantity),
                    "capped_quantity": int(r.quantity),
                    "threshold": float(r.threshold),
                }
                for r in capped.sort_values("original_quantity", ascending=False).itertuples()
            ],
        },
        "excluded_non_product_codes": [
            {
                "stock_code": r.stock_code,
                "description": r.description,
                "rows": int(r.rows),
                "units": int(r.units),
            }
            for r in excluded_codes.itertuples()
        ],
        "products": int(df["stock_code"].nunique()),
        "invoices": int(df["invoice"].nunique()),
        "date_from": df["invoice_date"].min().date().isoformat() if len(df) else None,
        "date_to": df["invoice_date"].max().date().isoformat() if len(df) else None,
    }
    return CleaningResult(clean=df, report=report)
