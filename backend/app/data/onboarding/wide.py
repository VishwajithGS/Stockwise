"""Wide sales files: one row per product, one column per date, quantities in the cells.

    SKU     Name           2025-04-01  2025-04-02  2025-04-03
    RICE5   Basmati 5 kg   3                       2

becomes one row per product and day with a quantity (blank and zero cells are
not sales): (RICE5, 2025-04-01, 3), (RICE5, 2025-04-03, 2). Date headers use the
same per-column format detection as dates in cells (ambiguous headers must be
chosen by the user). Wide rows have no invoice numbers or times.
"""

import pandas as pd

from app.data.onboarding import values

WIDE_COLUMNS = ["__row", "__source_column", "sku", "product_name", "unit_price", "date", "quantity"]


def date_columns(columns: list[str], mapped: set[str]) -> list[str]:
    """Headers (not mapped to a field) that read as dates in at least one format."""
    candidates = [c for c in columns if c not in mapped]
    if not candidates:
        return []
    headers = pd.Series(candidates, dtype=object)
    readable = pd.Series(False, index=headers.index)
    for fmt in values.DATE_FORMATS:
        readable |= values.parse_with(headers, fmt).notna()
    return [c for c, ok in zip(candidates, readable) if ok]


def detect_header_format(columns: list[str]) -> values.DateDetection:
    return values.detect_format(pd.Series(columns, dtype=object))


def reshape(frame: pd.DataFrame, mapping: dict[str, str | None], date_cols: list[str], fmt_key: str) -> pd.DataFrame:
    """Long rows (text values, like a long-format file) from a wide frame."""
    if not date_cols:
        return pd.DataFrame(columns=WIDE_COLUMNS)
    days = values.parse_dates(pd.Series(date_cols, dtype=object), fmt_key)
    day_text = {c: (d.strftime("%Y-%m-%d") if pd.notna(d) else None) for c, d in zip(date_cols, days)}
    ids = ["__row"] + [mapping[k] for k in ("sku", "product_name", "unit_price") if mapping.get(k)]
    long = frame[ids + date_cols].melt(id_vars=ids, value_vars=date_cols, var_name="__source_column",
                                       value_name="quantity")
    long = long[long["quantity"].notna()]
    long = long.rename(columns={mapping[k]: k for k in ("sku", "product_name", "unit_price") if mapping.get(k)})
    for k in ("sku", "product_name", "unit_price"):
        if k not in long.columns:
            long[k] = None
    long["date"] = long["__source_column"].map(day_text)
    # Zero cells are "no sale" in a wide file, not a zero-quantity line.
    numbers, _ = values.clean_numbers(long["quantity"])
    long = long[~(numbers == 0)]
    return long[WIDE_COLUMNS].sort_values(["__row", "date"], kind="stable").reset_index(drop=True)
