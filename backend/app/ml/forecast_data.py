"""Loading forecasting inputs from the database, cut at a date.

Training data is DAILY CUSTOMER DEMAND read through services.demand_source. In
simulation that is historical_sales (what customers asked for, per the dataset),
not the sales table. The sales table is capped by our
simulated stock, so during simulated stockouts it would show less than customers
wanted, and a model trained on it would learn to forecast our own stockouts.
(The dataset itself records the real shop's sales, so its stockouts still hide
some demand: the known limitation in ASSUMPTIONS.md.) In live mode it is the
business's own recorded sales, which carry the same limitation.

Every query stops at the end of `cutoff`: rows after it are never read.
"""

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ml.features import add_state_features, build_panel
from app.services import clock_service, demand_source

DEMAND_SQL = """
    SELECT hs.product_id,
           (hs.sold_at AT TIME ZONE :tz)::date AS day,
           SUM(hs.quantity)::float AS units,
           SUM(hs.quantity * hs.unit_price)::float AS revenue
    FROM {demand} hs
    WHERE hs.product_id = ANY(:ids) AND hs.sold_at < :end
    GROUP BY 1, 2
"""

CLOSED_SQL = text("SELECT day FROM store_days WHERE NOT is_open AND day <= :cutoff")

PRODUCTS_SQL = text(
    """
    SELECT p.id AS product_id, p.sku, p.name, p.category_id, c.name AS category_name
    FROM products p LEFT JOIN categories c ON c.id = p.category_id
    WHERE p.is_forecast_product AND p.is_active
    ORDER BY p.id
    """
)


@dataclass
class ForecastInputs:
    cutoff: date
    products: pd.DataFrame  # product_id, sku, name, category_id, category_name
    daily: pd.DataFrame  # product_id, day, units, revenue (days with demand, up to the cutoff)
    closed_days: list[date]  # past closed days up to the cutoff
    state: pd.DataFrame  # the open-day panel with state features (features.add_state_features)


def forecast_products(db: Session) -> pd.DataFrame:
    """Active products flagged as forecast products."""
    return pd.DataFrame(db.execute(PRODUCTS_SQL).mappings().all(),
                        columns=["product_id", "sku", "name", "category_id", "category_name"])


def load_daily_demand(db: Session, product_ids: list[int], cutoff: date) -> pd.DataFrame:
    rows = db.execute(
        demand_source.sql(db, DEMAND_SQL),
        demand_source.params(ids=list(product_ids), end=clock_service.day_start(cutoff + timedelta(days=1))),
    ).all()
    return pd.DataFrame(rows, columns=["product_id", "day", "units", "revenue"])


def load_closed_days(db: Session, cutoff: date) -> list[date]:
    return [r[0] for r in db.execute(CLOSED_SQL, {"cutoff": cutoff}).all()]


def load_inputs(db: Session, cutoff: date, products: pd.DataFrame | None = None) -> ForecastInputs:
    """Demand, calendar and features for the forecast products, up to `cutoff`."""
    products = forecast_products(db) if products is None else products
    ids = [int(p) for p in products["product_id"]]
    daily = load_daily_demand(db, ids, cutoff) if ids else pd.DataFrame(columns=["product_id", "day", "units", "revenue"])
    closed = load_closed_days(db, cutoff)
    panel = build_panel(daily, closed, cutoff)
    categories = products.set_index("product_id")["category_id"].fillna(-1).astype(int)
    state = add_state_features(panel, categories)
    return ForecastInputs(cutoff=cutoff, products=products, daily=daily, closed_days=closed, state=state)
