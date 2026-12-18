"""Product master data, forecast-product selection and the daily sales table."""

from datetime import date

import numpy as np
import pandas as pd

from app.data.config import FORECAST_PRODUCT_COUNT, FORECAST_SELECTION_CUTOFF


def build_products(
    clean: pd.DataFrame,
    *,
    forecast_count: int = FORECAST_PRODUCT_COUNT,
    selection_cutoff: date = FORECAST_SELECTION_CUTOFF,
) -> pd.DataFrame:
    """One row per stock code.

    - name: the canonical description (already applied by cleaning).
    - unit_price: median line price over the whole dataset, rounded to pence
      (static catalogue data; not used as a demand signal).
    - is_forecast_product: top `forecast_count` products by units sold strictly
      BEFORE `selection_cutoff`, so the choice uses no information from the
      simulated period. Ties are broken by stock code.
    """
    cutoff = pd.Timestamp(selection_cutoff)
    before = clean[clean["invoice_date"] < cutoff]
    units_before = before.groupby("stock_code")["quantity"].sum()

    products = (
        clean.groupby("stock_code")
        .agg(
            name=("description", "first"),
            unit_price=("price", "median"),
            total_units=("quantity", "sum"),
            lines=("quantity", "size"),
            first_sale=("invoice_date", "min"),
            last_sale=("invoice_date", "max"),
        )
        .reset_index()
    )
    products["unit_price"] = np.maximum(products["unit_price"].round(2), 0.01)
    products["units_before_cutoff"] = (
        products["stock_code"].map(units_before).fillna(0).astype("int64")
    )

    ranked = products[products["units_before_cutoff"] > 0].sort_values(
        ["units_before_cutoff", "stock_code"], ascending=[False, True]
    )
    forecast_codes = set(ranked["stock_code"].head(forecast_count))
    products["is_forecast_product"] = products["stock_code"].isin(forecast_codes)
    return products.sort_values("stock_code").reset_index(drop=True)


def build_daily(clean: pd.DataFrame, *, end: date | None = None) -> pd.DataFrame:
    """Daily units per product with missing days filled with zero.

    Each product gets one row per calendar day from its first sale to `end`
    (default: the last day in the data). Days before a product's first sale are
    not included, so a product's launch is not read as weeks of zero demand.

    store_open is False on days with no transactions at all in the dataset
    (the shop almost never trades on Saturdays and closes over Christmas);
    forecasting should treat those zeros differently from a day nobody bought.
    """
    d = clean.assign(
        date=clean["invoice_date"].dt.normalize(),
        revenue=clean["quantity"] * clean["price"],
    )
    daily = (
        d.groupby(["stock_code", "date"])
        .agg(
            units=("quantity", "sum"),
            revenue=("revenue", "sum"),
            lines=("quantity", "size"),
            invoices=("invoice", "nunique"),
        )
        .reset_index()
    )

    last_day = pd.Timestamp(end) if end else d["date"].max()
    first = daily.groupby("stock_code")["date"].min()
    all_days = pd.date_range(d["date"].min(), last_day, freq="D")

    # Cross join products x days, keep days from each product's first sale.
    codes = first.index.to_numpy()
    grid = pd.DataFrame(
        {
            "stock_code": np.repeat(codes, len(all_days)),
            "date": np.tile(all_days.to_numpy(), len(codes)),
        }
    )
    grid = grid[grid["date"] >= grid["stock_code"].map(first)]

    out = grid.merge(daily, on=["stock_code", "date"], how="left")
    out[["units", "lines", "invoices"]] = (
        out[["units", "lines", "invoices"]].fillna(0).astype("int64")
    )
    out["revenue"] = out["revenue"].fillna(0.0).round(2)

    open_days = set(d["date"].unique())
    out["store_open"] = out["date"].isin(open_days)
    out["stock_code"] = out["stock_code"].astype("string")
    return out.sort_values(["stock_code", "date"]).reset_index(drop=True)
