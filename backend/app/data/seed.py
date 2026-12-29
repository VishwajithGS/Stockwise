"""CLI: load the prepared dataset and the synthetic values into PostgreSQL.

    python -m app.data.prepare                 # once, creates data/processed/
    python -m app.data.seed                    # first load
    python -m app.data.seed --reset            # wipe dataset tables and reload (keeps users)
    python -m app.data.seed --start-date 2011-03-07 --demo-password secret123

Steps: categories -> synthetic suppliers -> products (with synthetic costs) ->
historical sales (COPY) -> settings -> demo users -> import report -> clock reset
to the start date (imports history before it and sets starting stock).
"""

import argparse
import io
import json
import logging
import sys
import time
from datetime import date

import pandas as pd
from sqlalchemy import func, insert, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core import db as core_db
from app.core.errors import AppError
from app.core.security import hash_password
from app.data.categories import CATEGORY_NAMES, categorise
from app.data.config import CLEAN_PARQUET, PRODUCTS_PARQUET, RAW_XLSX, REPORT_JSON
from app.data.synthetic import HOLDING_COST_RATE, SyntheticPlan, make_plan, to_money, unit_cost
from app.models import (
    AppSettings,
    Category,
    DataImportRun,
    Product,
    Role,
    Supplier,
    User,
)
from app.services import calendar_service, simulation_service

logger = logging.getLogger("stockwise.seed")

DEMO_USERS = [
    ("Demo Owner", "owner@stockwise.example.com", Role.OWNER),
    ("Demo Inventory Manager", "manager@stockwise.example.com", Role.INVENTORY_MANAGER),
    ("Demo Sales Staff", "staff@stockwise.example.com", Role.SALES_STAFF),
]

# Tables holding dataset-derived and timeline data. Users are never touched.
RESET_TABLES = [
    "sales",
    "historical_sales",
    "stock_movements",
    "products",
    "categories",
    "suppliers",
    "app_settings",
    "data_import_runs",
    "simulation_state",
    "store_days",
    "daily_stock",
    "association_rules",
    "backtest_forecasts",
    "backtest_runs",
]

HISTORY_COLUMNS = [
    "product_id",
    "invoice_no",
    "sold_at",
    "quantity",
    "unit_price",
    "customer_ref",
    "country",
    "was_capped",
    "original_quantity",
]
COPY_CHUNK_ROWS = 100_000


class SeedError(Exception):
    pass


def _check_inputs() -> None:
    missing = [p for p in (CLEAN_PARQUET, PRODUCTS_PARQUET, REPORT_JSON) if not p.exists()]
    if missing:
        raise SeedError(
            "Processed data not found: "
            + ", ".join(p.name for p in missing)
            + ". Run `python -m app.data.prepare` first."
        )


def reset_tables(db: Session) -> None:
    db.execute(text(f"TRUNCATE {', '.join(RESET_TABLES)} RESTART IDENTITY CASCADE"))


def seed_categories(db: Session) -> dict[str, int]:
    rows = db.execute(
        insert(Category).returning(Category.id, Category.name),
        [{"name": name} for name in CATEGORY_NAMES],
    ).all()
    return {name: cid for cid, name in rows}


def seed_suppliers(db: Session, plan: SyntheticPlan) -> dict[str, int]:
    ids = {}
    for s in plan.suppliers:
        supplier = Supplier(
            name=s.name,
            contact_name=f"Supplier {s.code} orders desk",
            email=f"orders@supplier-{s.code.lower()}.example.com",
            avg_lead_time_days=s.avg_lead_time_days,
            lead_time_std_days=s.lead_time_std_days,
            is_synthetic=True,
        )
        db.add(supplier)
        db.flush()
        ids[s.code] = supplier.id
    return ids


def build_product_rows(
    products: pd.DataFrame,
    plan: SyntheticPlan,
    category_ids: dict[str, int],
    supplier_ids: dict[str, int],
) -> list[dict]:
    rows = []
    for p in products.itertuples(index=False):
        category = categorise(p.name)
        price = to_money(float(p.unit_price))
        rows.append(
            {
                "sku": str(p.stock_code),
                "name": str(p.name)[:255],
                "category_id": category_ids[category],
                "supplier_id": supplier_ids[plan.supplier_for(category).code],
                "unit_price": price,
                "unit_cost": unit_cost(price, plan.margin_factors[category]),
                "current_stock": 0,
                "is_synthetic_cost": True,
                "is_forecast_product": bool(p.is_forecast_product),
            }
        )
    return rows


def seed_products(db: Session, rows: list[dict]) -> dict[str, int]:
    result = db.execute(insert(Product).returning(Product.id, Product.sku), rows).all()
    return {sku: pid for pid, sku in result}


def history_frame(clean: pd.DataFrame, product_ids: dict[str, int]) -> pd.DataFrame:
    """Cleaned lines in historical_sales column order. Dataset times are taken as UTC."""
    return pd.DataFrame(
        {
            "product_id": clean["stock_code"].map(product_ids).astype("int64"),
            "invoice_no": clean["invoice"],
            "sold_at": clean["invoice_date"].dt.tz_localize("UTC"),
            "quantity": clean["quantity"].astype("int64"),
            "unit_price": clean["price"].round(2),
            "customer_ref": clean["customer_id"],
            "country": clean["country"],
            "was_capped": clean["was_capped"].astype(bool),
            "original_quantity": clean["original_quantity"].astype("Int64"),
        }
    )[HISTORY_COLUMNS]


def copy_history(db: Session, frame: pd.DataFrame) -> int:
    """Bulk-load historical_sales with PostgreSQL COPY (inside the session's transaction)."""
    cursor = db.connection().connection.driver_connection.cursor()
    sql = f"COPY historical_sales ({', '.join(HISTORY_COLUMNS)}) FROM STDIN WITH (FORMAT csv)"
    with cursor.copy(sql) as copy:
        for start in range(0, len(frame), COPY_CHUNK_ROWS):
            buf = io.StringIO()
            frame.iloc[start : start + COPY_CHUNK_ROWS].to_csv(
                buf, index=False, header=False, date_format="%Y-%m-%d %H:%M:%S%z"
            )
            copy.write(buf.getvalue())
    return len(frame)


def seed_demo_users(db: Session, password: str) -> list[str]:
    created = []
    for name, email, role in DEMO_USERS:
        if db.scalar(select(User.id).where(func.lower(User.email) == email)) is not None:
            continue
        db.add(User(name=name, email=email, password_hash=hash_password(password), role=role))
        created.append(email)
    db.flush()
    return created


def run(*, reset: bool, start_date: date, demo_password: str, demo_users: bool = True) -> dict:
    """Load the dataset. demo_users=False (the in-app reset back to simulation) never
    creates the demo accounts, whose password is public."""
    _check_inputs()
    if demo_users and len(demo_password) < 8:
        raise SeedError("The demo password must be at least 8 characters.")
    started = time.perf_counter()

    products = pd.read_parquet(PRODUCTS_PARQUET)
    clean = pd.read_parquet(CLEAN_PARQUET)
    cleaning_report = json.loads(REPORT_JSON.read_text(encoding="utf-8"))
    plan = make_plan(settings.SYNTHETIC_SEED)

    # Looked up at call time, so tests (and the in-app reload job) use their database.
    with core_db.SessionLocal() as db:
        existing = db.scalar(select(func.count(Product.id))) or 0
        if existing and not reset:
            raise SeedError(
                f"The database already has {existing} products. "
                "Run with --reset to wipe dataset data and reload it (users are kept)."
            )
        if reset:
            logger.info("Wiping dataset and timeline tables (users are kept)...")
            reset_tables(db)

        category_ids = seed_categories(db)
        supplier_ids = seed_suppliers(db, plan)
        product_ids = seed_products(
            db, build_product_rows(products, plan, category_ids, supplier_ids)
        )
        logger.info("Inserted %d categories, %d suppliers, %d products",
                    len(category_ids), len(supplier_ids), len(product_ids))

        history = history_frame(clean, product_ids)
        copied = copy_history(db, history)
        logger.info("Copied %d historical sales lines", copied)
        days, open_days = calendar_service.rebuild_store_days(db)
        logger.info("Trading calendar: %d days, %d open", days, open_days)

        db.add(AppSettings(id=1, holding_cost_rate=HOLDING_COST_RATE, holding_cost_is_synthetic=True))
        new_users = seed_demo_users(db, demo_password) if demo_users else []

        seed_summary = {
            "categories": len(category_ids),
            "suppliers": len(supplier_ids),
            "products": len(product_ids),
            "forecast_products": int(products["is_forecast_product"].sum()),
            "historical_sales": copied,
        }
        db.add(
            DataImportRun(
                kind="dataset_seed",
                source_file=RAW_XLSX.name,
                report={
                    "cleaning": cleaning_report,
                    "synthetic": plan.as_report(),
                    "seed": seed_summary,
                },
            )
        )
        db.commit()
        db.execute(text("ANALYZE historical_sales"))
        db.commit()

        logger.info("Setting the simulation clock to %s...", start_date.isoformat())
        reset_result = simulation_service.set_start_date(db, start_date)

    return {
        **seed_summary,
        "new_demo_users": new_users,
        "start_date": reset_result.start_date.isoformat(),
        "imported_sales": reset_result.imported_sales,
        "products_stocked": reset_result.products_stocked,
        "starting_units": reset_result.starting_units,
        "plan": plan,
        "seconds": round(time.perf_counter() - started, 1),
    }


def print_summary(result: dict, demo_password: str) -> None:
    plan: SyntheticPlan = result["plan"]
    print()
    print(f"Seeded in {result['seconds']}s")
    print(f"  Categories:        {result['categories']}")
    print(f"  Suppliers:         {result['suppliers']} (synthetic)")
    print(f"  Products:          {result['products']:,} "
          f"({result['forecast_products']} forecast products)")
    print(f"  Historical lines:  {result['historical_sales']:,}")
    print(f"  Clock start date:  {result['start_date']}")
    print(f"  Imported sales before start: {result['imported_sales']:,}")
    print(f"  Products with starting stock: {result['products_stocked']:,} "
          f"({result['starting_units']:,} units)")
    print()
    print("Synthetic suppliers (lead time mean / std, days):")
    for s in plan.suppliers:
        print(f"  {s.name:<50} {s.avg_lead_time_days:>4.0f} / {s.lead_time_std_days:.1f}")
    print("Cost factors (unit_cost = unit_price x factor):")
    for name, factor in plan.margin_factors.items():
        print(f"  {name:<26} {factor:.2f}")
    if result["new_demo_users"]:
        print()
        print(f"Demo users created (password: {demo_password}):")
        for email in result["new_demo_users"]:
            print(f"  {email}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the database from data/processed/.")
    parser.add_argument("--reset", action="store_true",
                        help="wipe dataset and timeline tables first (users are kept)")
    parser.add_argument("--start-date", type=date.fromisoformat, default=settings.SIM_START_DATE,
                        help="simulation start date (default: SIM_START_DATE)")
    parser.add_argument("--demo-password", default="demo12345",
                        help="password for the demo users (default: demo12345)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        result = run(reset=args.reset, start_date=args.start_date,
                     demo_password=args.demo_password)
    except (SeedError, AppError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    print_summary(result, args.demo_password)


if __name__ == "__main__":
    main()
