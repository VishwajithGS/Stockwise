"""Product master, forecast selection, daily table, categories and synthetic values."""

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from app.data.aggregate import build_daily, build_products
from app.data.categories import CATEGORY_NAMES, OTHER, categorise
from app.data.synthetic import (
    LEAD_TIME_MEAN_RANGE,
    MARGIN_FACTOR_RANGE,
    make_plan,
    unit_cost,
)


def clean_frame(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["stock_code", "description", "quantity", "invoice_date", "price", "invoice"])
    df["invoice_date"] = pd.to_datetime(df["invoice_date"])
    return df


class TestForecastSelection:
    def test_only_sales_before_cutoff_count(self):
        clean = clean_frame(
            [
                ("A", "EARLY BESTSELLER", 100, "2010-12-30", 1.0, "1"),
                ("B", "LATE BLOCKBUSTER", 10, "2010-12-30", 1.0, "2"),
                # B sells hugely after the cutoff; that must not affect the selection.
                ("B", "LATE BLOCKBUSTER", 100000, "2011-01-01", 1.0, "3"),
                ("C", "ONLY AFTER CUTOFF", 500000, "2011-06-01", 1.0, "4"),
            ]
        )
        products = build_products(clean, forecast_count=1, selection_cutoff=date(2011, 1, 1))
        flags = dict(zip(products["stock_code"], products["is_forecast_product"]))
        assert flags == {"A": True, "B": False, "C": False}

    def test_products_never_sold_before_cutoff_are_not_selected(self):
        clean = clean_frame(
            [("A", "X", 5, "2010-01-01", 1.0, "1"), ("B", "Y", 9, "2011-03-01", 1.0, "2")]
        )
        products = build_products(clean, forecast_count=10, selection_cutoff=date(2011, 1, 1))
        assert products.loc[products["stock_code"] == "B", "is_forecast_product"].item() is False

    def test_median_price_rounded_to_pence(self):
        clean = clean_frame(
            [("A", "X", 1, "2010-01-01", 0.85, "1"), ("A", "X", 1, "2010-01-02", 0.86, "2"),
             ("A", "X", 1, "2010-01-03", 1.65, "3")]
        )
        assert build_products(clean)["unit_price"].item() == pytest.approx(0.86)


class TestDailyTable:
    def test_zero_filled_from_first_sale(self):
        clean = clean_frame(
            [
                ("A", "X", 3, "2010-01-04 10:00", 2.0, "1"),
                ("A", "X", 2, "2010-01-04 15:00", 2.0, "2"),
                ("A", "X", 5, "2010-01-07 09:00", 2.0, "3"),
                ("B", "Y", 1, "2010-01-06 09:00", 1.0, "3"),
            ]
        )
        daily = build_daily(clean)
        a = daily[daily["stock_code"] == "A"]
        assert a["date"].dt.date.tolist() == [date(2010, 1, d) for d in (4, 5, 6, 7)]
        assert a["units"].tolist() == [5, 0, 0, 5]
        assert a["revenue"].tolist() == [10.0, 0.0, 0.0, 10.0]
        # B starts on its first sale, not at the start of the data
        b = daily[daily["stock_code"] == "B"]
        assert b["date"].dt.date.tolist() == [date(2010, 1, 6), date(2010, 1, 7)]
        # Units are preserved
        assert daily["units"].sum() == clean["quantity"].sum()

    def test_store_closed_days_flagged(self):
        clean = clean_frame(
            [("A", "X", 1, "2010-01-04", 1.0, "1"), ("A", "X", 1, "2010-01-06", 1.0, "2")]
        )
        daily = build_daily(clean)
        assert daily["store_open"].tolist() == [True, False, True]


class TestCategories:
    @pytest.mark.parametrize(
        "description,expected",
        [
            ("WHITE HANGING HEART T-LIGHT HOLDER", "Candles & Lighting"),
            ("JUMBO BAG RED RETROSPOT", "Bags"),
            ("PAPER CHAIN KIT 50'S CHRISTMAS", "Christmas"),
            ("REGENCY CAKESTAND 3 TIER", "Kitchen & Dining"),
            ("PACK OF 72 RETROSPOT CAKE CASES", "Party & Gifts"),
            ("ASSORTED COLOUR BIRD ORNAMENT", "Garden & Outdoor"),
            ("SOMBRERO", OTHER),
            ("", OTHER),
            (None, OTHER),
        ],
    )
    def test_keyword_rules(self, description, expected):
        assert categorise(description) == expected

    def test_whole_words_only(self):
        # "POT" must not match inside "TEAPOT" (which is kitchen, not storage)
        assert categorise("TEAPOT") == "Kitchen & Dining"
        assert categorise("SPOTTY") == OTHER


class TestSyntheticPlan:
    def test_same_seed_same_values(self):
        assert make_plan(42) == make_plan(42)
        assert make_plan(42) != make_plan(7)

    def test_values_within_documented_ranges(self):
        plan = make_plan(42)
        assert len(plan.suppliers) == 5
        for s in plan.suppliers:
            assert LEAD_TIME_MEAN_RANGE[0] <= s.avg_lead_time_days <= LEAD_TIME_MEAN_RANGE[1]
            assert 0 < s.lead_time_std_days < s.avg_lead_time_days
        assert set(plan.margin_factors) == set(CATEGORY_NAMES)
        for factor in plan.margin_factors.values():
            assert MARGIN_FACTOR_RANGE[0] <= factor <= MARGIN_FACTOR_RANGE[1]

    def test_every_category_has_a_supplier(self):
        plan = make_plan(42)
        for name in CATEGORY_NAMES:
            assert plan.supplier_for(name)

    def test_unit_cost(self):
        assert unit_cost(Decimal("2.95"), 0.68) == Decimal("2.01")
        assert unit_cost(Decimal("0.01"), 0.55) == Decimal("0.01")  # never below a penny
