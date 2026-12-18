"""Read the raw Online Retail II workbook.

Reading the xlsx (two sheets, ~1.07M rows) takes minutes, so it is converted to
Parquet once and the Parquet file is read afterwards.
"""

import logging
from pathlib import Path

import pandas as pd

from app.data.config import RAW_COLUMNS, RAW_PARQUET, RAW_XLSX

logger = logging.getLogger("stockwise.data")


def normalise_raw(df: pd.DataFrame) -> pd.DataFrame:
    """Rename columns and give every column a stable dtype (no cleaning yet)."""
    missing = set(RAW_COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"Missing columns: {', '.join(sorted(missing))}")
    df = df[list(RAW_COLUMNS)].rename(columns=RAW_COLUMNS)
    out = pd.DataFrame(
        {
            "invoice": df["invoice"].astype("string").str.strip(),
            "stock_code": df["stock_code"].astype("string").str.strip().str.upper(),
            "description": df["description"].astype("string"),
            "quantity": pd.to_numeric(df["quantity"], errors="coerce").astype("Int64"),
            "invoice_date": pd.to_datetime(df["invoice_date"], errors="coerce"),
            "price": pd.to_numeric(df["price"], errors="coerce").astype("float64"),
            "customer_id": pd.to_numeric(df["customer_id"], errors="coerce")
            .astype("Int64")
            .astype("string"),
            "country": df["country"].astype("string"),
        }
    )
    return out


def read_xlsx(path: Path = RAW_XLSX) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Download Online Retail II from the UCI repository "
            "and place it there."
        )
    logger.info("Reading %s (both sheets; this takes a few minutes)...", path.name)
    # The numeric-looking columns are read as text so codes like 85123A or
    # invoice C489449 keep their exact form.
    sheets = pd.read_excel(
        path,
        sheet_name=None,
        engine="openpyxl",
        dtype={"Invoice": str, "StockCode": str, "Description": str, "Country": str},
    )
    frames = []
    for name, sheet in sheets.items():
        logger.info("  sheet %s: %d rows", name, len(sheet))
        sheet = normalise_raw(sheet)
        sheet["source_sheet"] = name
        frames.append(sheet)
    combined = pd.concat(frames, ignore_index=True)
    combined["source_sheet"] = combined["source_sheet"].astype("string")
    return combined


def load_raw(*, refresh: bool = False) -> pd.DataFrame:
    """The combined raw data, from the Parquet cache when it exists."""
    if RAW_PARQUET.exists() and not refresh:
        logger.info("Reading cached %s", RAW_PARQUET.name)
        return pd.read_parquet(RAW_PARQUET)
    df = read_xlsx()
    RAW_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(RAW_PARQUET, index=False)
    logger.info("Saved %s (%d rows)", RAW_PARQUET.name, len(df))
    return df


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    load_raw(refresh=True)
