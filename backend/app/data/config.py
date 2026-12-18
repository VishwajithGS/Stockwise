"""Paths and constants for the data pipeline. Every rule's constant lives here so
ASSUMPTIONS.md and the cleaning report can point to one place."""

from datetime import date
from pathlib import Path

from app.core.config import BACKEND_DIR

REPO_DIR = BACKEND_DIR.parent
RAW_DIR = REPO_DIR / "data" / "raw"
PROCESSED_DIR = REPO_DIR / "data" / "processed"

RAW_XLSX = RAW_DIR / "online_retail_II.xlsx"

# Outputs of `python -m app.data.prepare`
RAW_PARQUET = PROCESSED_DIR / "online_retail_raw.parquet"
CLEAN_PARQUET = PROCESSED_DIR / "sales_clean.parquet"
PRODUCTS_PARQUET = PROCESSED_DIR / "products.parquet"
DAILY_PARQUET = PROCESSED_DIR / "daily_sales.parquet"
REPORT_JSON = PROCESSED_DIR / "cleaning_report.json"

# Column names used throughout the pipeline (the xlsx headers, normalised).
RAW_COLUMNS = {
    "Invoice": "invoice",
    "StockCode": "stock_code",
    "Description": "description",
    "Quantity": "quantity",
    "InvoiceDate": "invoice_date",
    "Price": "price",
    "Customer ID": "customer_id",
    "Country": "country",
}

# --- Rule: non-product codes -------------------------------------------------
# Real products have a 5-digit code, optionally followed by up to 2 letters
# (e.g. 85123A, 15056BL). Everything else (POST, DOT, M, C2, BANK CHARGES,
# AMAZONFEE, gift_0001_10, ...) is a fee, charge, adjustment or voucher.
PRODUCT_CODE_PATTERN = r"^\d{5}[A-Z]{0,2}$"
# Descriptions that mark a line as a non-product even when the code looks valid
# (matched on the upper-cased description). Anchored where a bare word would hit
# real products, e.g. "FRENCH CARRIAGE LANTERN" or "CARRIAGE CLOCK".
NON_PRODUCT_DESCRIPTION_PATTERN = (
    r"\bPOSTAGE\b|^CARRIAGE$|NEXT DAY CARRIAGE|^MANUAL$|\bDISCOUNT\b|BANK CHARGES?|"
    r"\bSAMPLES?\b|\bADJUST(?:MENT)?\b|AMAZON FEE|^TEST$|TEST PRODUCT|GIFT VOUCHER|"
    r"CRUK COMMISSION"
)

# --- Rule: outlier quantities -------------------------------------------------
# A line is an outlier when its quantity is above
#     max(OUTLIER_MULTIPLIER x the product's OUTLIER_PERCENTILE line quantity, OUTLIER_MIN_QUANTITY)
# and is capped (not removed) to that threshold. Using a high percentile rather
# than the median keeps regular bulk buyers (who order big again and again) out
# of the rule: on the real data no product has more than 3 lines flagged.
OUTLIER_PERCENTILE = 0.95
OUTLIER_MULTIPLIER = 20
OUTLIER_MIN_QUANTITY = 500

# --- Forecast products --------------------------------------------------------
FORECAST_PRODUCT_COUNT = 100
# Only sales strictly before this date are used to rank forecast products, so the
# selection never uses information from the simulated period.
FORECAST_SELECTION_CUTOFF = date(2011, 1, 1)
