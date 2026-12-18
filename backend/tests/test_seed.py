"""Seed helpers: product rows with synthetic costs, and the COPY bulk load."""

from decimal import Decimal

import pandas as pd
from sqlalchemy import select

from app.data.seed import (
    build_product_rows,
    copy_history,
    history_frame,
    seed_categories,
    seed_products,
    seed_suppliers,
)
from app.data.synthetic import make_plan
from app.models import Category, HistoricalSale, Product, Supplier


def test_seed_products_and_copy_history(db):
    plan = make_plan(42)
    products = pd.DataFrame(
        {
            "stock_code": ["85123A", "22423"],
            "name": ["WHITE HANGING HEART T-LIGHT HOLDER", "REGENCY CAKESTAND 3 TIER"],
            "unit_price": [2.95, 12.75],
            "is_forecast_product": [True, False],
        }
    )
    category_ids = seed_categories(db)
    supplier_ids = seed_suppliers(db, plan)
    product_ids = seed_products(db, build_product_rows(products, plan, category_ids, supplier_ids))

    clean = pd.DataFrame(
        {
            "invoice": pd.array(["489434", "489435"], dtype="string"),
            "stock_code": pd.array(["85123A", "22423"], dtype="string"),
            "invoice_date": pd.to_datetime(["2009-12-01 07:45", "2009-12-01 07:46"]),
            "quantity": [6, 2400],
            "price": [2.55, 10.95],
            "customer_id": pd.array(["13085", None], dtype="string"),
            "country": pd.array(["United Kingdom", "France, Metropolitan"], dtype="string"),
            "was_capped": [False, True],
            "original_quantity": pd.array([None, 80995], dtype="Int64"),
        }
    )
    assert copy_history(db, history_frame(clean, product_ids)) == 2
    db.commit()

    # Products: synthetic cost from the category factor, forecast flag carried over.
    heart = db.scalar(select(Product).where(Product.sku == "85123A"))
    category = db.get(Category, heart.category_id)
    assert category.name == "Candles & Lighting"
    factor = plan.margin_factors["Candles & Lighting"]
    assert heart.unit_price == Decimal("2.95")
    assert heart.unit_cost == (Decimal("2.95") * Decimal(str(factor))).quantize(Decimal("0.01"))
    assert heart.is_synthetic_cost and heart.is_forecast_product
    assert db.get(Supplier, heart.supplier_id).is_synthetic

    # History: COPY kept times as UTC, NULLs, quoted commas and the capping info.
    rows = db.scalars(select(HistoricalSale).order_by(HistoricalSale.id)).all()
    assert rows[0].sold_at.isoformat() == "2009-12-01T07:45:00+00:00"
    assert rows[0].customer_ref == "13085" and rows[0].original_quantity is None
    assert rows[1].customer_ref is None
    assert rows[1].country == "France, Metropolitan"
    assert rows[1].was_capped and rows[1].original_quantity == 80995
    assert rows[1].unit_price == Decimal("10.95")
