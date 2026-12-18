"""CLI: clean the Online Retail II dataset and write the processed files.

    python -m app.data.prepare            # uses the cached raw Parquet if present
    python -m app.data.prepare --refresh  # re-read the xlsx first

Outputs (data/processed/, gitignored):
    online_retail_raw.parquet  combined raw sheets (cache of the slow xlsx read)
    sales_clean.parquet        cleaned sales lines
    products.parquet           one row per product (name, price, forecast flag, ...)
    daily_sales.parquet        units per product per day, zero-filled
    cleaning_report.json       rows removed per rule, capped outliers, ...
"""

import argparse
import json
import logging
import time
from datetime import datetime, timezone

from app.data.aggregate import build_daily, build_products
from app.data.cleaning import clean_sales
from app.data.config import (
    CLEAN_PARQUET,
    DAILY_PARQUET,
    FORECAST_PRODUCT_COUNT,
    FORECAST_SELECTION_CUTOFF,
    PROCESSED_DIR,
    PRODUCTS_PARQUET,
    REPORT_JSON,
)
from app.data.loading import load_raw

logger = logging.getLogger("stockwise.data")

CLEAN_COLUMNS = [
    "invoice",
    "stock_code",
    "description",
    "quantity",
    "invoice_date",
    "price",
    "customer_id",
    "country",
    "was_capped",
    "original_quantity",
]


def run(*, refresh: bool = False) -> dict:
    started = time.perf_counter()
    raw = load_raw(refresh=refresh)
    logger.info("Raw rows: %d", len(raw))

    result = clean_sales(raw)
    clean = result.clean[CLEAN_COLUMNS]
    logger.info("Clean rows: %d", len(clean))

    products = build_products(clean)
    daily = build_daily(clean)

    report = result.report
    # Wall-clock timestamp: when the file was produced (technical, not business time).
    report["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report["forecast_products"] = {
        "count": int(products["is_forecast_product"].sum()),
        "rule": (
            f"Top {FORECAST_PRODUCT_COUNT} products by units sold before "
            f"{FORECAST_SELECTION_CUTOFF.isoformat()} (after cleaning). Later sales are not "
            "used, so the selection carries no information from the simulated period."
        ),
        "selection_cutoff": FORECAST_SELECTION_CUTOFF.isoformat(),
    }
    report["daily_table"] = {
        "rows": int(len(daily)),
        "rule": (
            "One row per product per calendar day from the product's first sale to the "
            "last day of the data; days without sales are zero. store_open is false on "
            "days with no transactions in the whole dataset."
        ),
        "store_closed_days": int((~daily.drop_duplicates("date")["store_open"]).sum()),
    }
    report["known_limitations"] = [
        "Sales are used as a proxy for demand. When an item was out of stock, customers "
        "could not buy it, so the data understates true demand on those days.",
        "Prices are wholesale prices from a UK online retailer; most customers are businesses.",
    ]

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    clean.to_parquet(CLEAN_PARQUET, index=False)
    products.to_parquet(PRODUCTS_PARQUET, index=False)
    daily.to_parquet(DAILY_PARQUET, index=False)
    REPORT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    logger.info("Wrote %s, %s, %s, %s", CLEAN_PARQUET.name, PRODUCTS_PARQUET.name,
                DAILY_PARQUET.name, REPORT_JSON.name)
    logger.info("Done in %.1fs", time.perf_counter() - started)
    return report


def print_summary(report: dict) -> None:
    print()
    print(f"Raw rows:   {report['raw_rows']:>10,}")
    for rule in report["rules"]:
        print(f"  - {rule['rule']:<24} {rule['rows_removed']:>9,} rows  "
              f"{rule['units_removed']:>10,} units")
    print(f"Clean rows: {report['clean_rows']:>10,}  ({report['clean_units']:,} units)")
    o = report["outliers"]
    print(f"Outlier lines capped: {o['lines_capped']:,} "
          f"({o['units_removed_by_capping']:,} units removed by capping)")
    print(f"Products: {report['products']:,}   Invoices: {report['invoices']:,}   "
          f"Dates: {report['date_from']} to {report['date_to']}")
    print(f"Forecast products: {report['forecast_products']['count']}")
    print(f"Daily table rows: {report['daily_table']['rows']:,}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean Online Retail II into data/processed/.")
    parser.add_argument("--refresh", action="store_true", help="re-read the xlsx (slow)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    print_summary(run(refresh=args.refresh))


if __name__ == "__main__":
    main()
