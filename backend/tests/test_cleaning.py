"""Cleaning rules on small hand-built frames (no xlsx or database needed)."""

import pandas as pd
import pytest

from app.data.cleaning import (
    canonical_descriptions,
    cancelled_originals_mask,
    cap_outliers,
    clean_sales,
    non_product_mask,
    outlier_thresholds,
)
from app.data.config import OUTLIER_MIN_QUANTITY, OUTLIER_MULTIPLIER


def line(
    invoice="500001",
    code="85123A",
    qty=6,
    price=2.55,
    when="2010-06-01 10:00",
    customer="12345",
    desc="WHITE HANGING HEART T-LIGHT HOLDER",
    country="United Kingdom",
    sheet="Year 2009-2010",
):
    return {
        "invoice": invoice,
        "stock_code": code,
        "description": desc,
        "quantity": qty,
        "invoice_date": pd.Timestamp(when),
        "price": price,
        "customer_id": customer,
        "country": country,
        "source_sheet": sheet,
    }


def frame(*rows) -> pd.DataFrame:
    df = pd.DataFrame(list(rows))
    return df.astype(
        {
            "invoice": "string",
            "stock_code": "string",
            "description": "string",
            "quantity": "Int64",
            "customer_id": "string",
            "country": "string",
            "source_sheet": "string",
        }
    )


def rule_counts(report) -> dict[str, int]:
    return {r["rule"]: r["rows_removed"] for r in report["rules"]}


def test_valid_lines_are_kept_unchanged():
    result = clean_sales(frame(line(invoice="1"), line(invoice="2", qty=12)))
    assert len(result.clean) == 2
    assert result.clean["quantity"].tolist() == [6, 12]
    assert result.report["rows_removed"] == 0


def test_cancelled_invoices_removed():
    result = clean_sales(frame(line(invoice="1"), line(invoice="C2", qty=-3)))
    assert result.clean["invoice"].tolist() == ["1"]
    assert rule_counts(result.report)["cancelled_invoices"] == 1


@pytest.mark.parametrize(
    "code,desc",
    [
        ("POST", "POSTAGE"),
        ("DOT", "DOTCOM POSTAGE"),
        ("M", "Manual"),
        ("C2", "CARRIAGE"),
        ("D", "Discount"),
        ("BANK CHARGES", "Bank Charges"),
        ("AMAZONFEE", "AMAZON FEE"),
        ("GIFT_0001_20", "Dotcomgiftshop Gift Voucher £20.00"),
        ("TEST001", "This is a test product."),
        ("23444", "NEXT DAY CARRIAGE"),
        ("21181", "ADJUSTMENT"),
        ("21656", "SAMPLES"),
    ],
)
def test_non_product_lines_removed(code, desc):
    df = frame(line(code=code, desc=desc))
    assert non_product_mask(df).tolist() == [True]


@pytest.mark.parametrize(
    "code,desc",
    [
        ("23099", "FRENCH CARRIAGE LANTERN"),
        ("85168B", "BLACK BAROQUE CARRIAGE CLOCK"),
        ("85123A", "WHITE HANGING HEART T-LIGHT HOLDER"),
        ("15056BL", "EDWARDIAN PARASOL BLACK"),
        ("22423", "REGENCY CAKESTAND 3 TIER"),
    ],
)
def test_real_products_are_not_treated_as_fees(code, desc):
    assert non_product_mask(frame(line(code=code, desc=desc))).tolist() == [False]


def test_non_positive_quantity_and_invalid_price_removed():
    result = clean_sales(
        frame(
            line(invoice="1"),
            line(invoice="2", qty=0),
            line(invoice="3", qty=-5),
            line(invoice="4", price=0.0),
            line(invoice="5", price=0.001),
            line(invoice="6", price=-11062.06),
        )
    )
    counts = rule_counts(result.report)
    assert counts["non_positive_quantity"] == 2
    assert counts["invalid_price"] == 3
    assert result.clean["invoice"].tolist() == ["1"]


def test_exact_duplicates_keep_first_copy_only():
    result = clean_sales(frame(line(invoice="1"), line(invoice="1"), line(invoice="1", qty=7)))
    assert rule_counts(result.report)["duplicate_lines"] == 1
    assert sorted(result.clean["quantity"].tolist()) == [6, 7]


def test_overlapping_sheet_copy_dropped():
    result = clean_sales(
        frame(
            line(invoice="536365", sheet="Year 2009-2010"),
            line(invoice="536365", sheet="Year 2010-2011"),
            line(invoice="536366", sheet="Year 2010-2011"),
        )
    )
    assert rule_counts(result.report)["overlapping_sheets"] == 1
    assert len(result.clean) == 2


def test_each_row_counted_under_first_rule_only():
    # Cancelled AND non-product AND negative: counted once, as a cancellation.
    result = clean_sales(frame(line(invoice="1"), line(invoice="C9", code="POST", qty=-1)))
    counts = rule_counts(result.report)
    assert counts["cancelled_invoices"] == 1
    assert counts["non_product_codes"] == 0
    assert counts["non_positive_quantity"] == 0
    assert result.report["raw_rows"] - sum(counts.values()) == result.report["clean_rows"]


class TestCancelledOriginals:
    def test_fully_cancelled_original_removed(self):
        result = clean_sales(
            frame(
                line(invoice="1", qty=80995, when="2011-12-09 09:15"),
                line(invoice="C2", qty=-80995, when="2011-12-09 09:27"),
                line(invoice="3", qty=6, when="2011-12-09 10:00"),
            )
        )
        assert rule_counts(result.report)["cancelled_originals"] == 1
        assert result.clean["invoice"].tolist() == ["3"]

    def test_one_cancellation_removes_only_one_original(self):
        lines = frame(
            line(invoice="1", qty=12, when="2010-01-01"),
            line(invoice="2", qty=12, when="2010-01-05"),
        )
        canc = frame(line(invoice="C3", qty=-12, when="2010-01-06"))
        mask = cancelled_originals_mask(lines, canc)
        # The most recent original before the cancellation is the one removed.
        assert mask.tolist() == [False, True]

    def test_partial_cancellation_not_matched(self):
        lines = frame(line(invoice="1", qty=12))
        canc = frame(line(invoice="C2", qty=-5, when="2010-06-02"))
        assert cancelled_originals_mask(lines, canc).tolist() == [False]

    def test_cancellation_before_original_not_matched(self):
        lines = frame(line(invoice="1", qty=12, when="2010-06-05"))
        canc = frame(line(invoice="C2", qty=-12, when="2010-06-01"))
        assert cancelled_originals_mask(lines, canc).tolist() == [False]

    def test_other_customer_or_missing_customer_not_matched(self):
        lines = frame(line(invoice="1", qty=12, customer="111"), line(invoice="2", qty=12, customer=None))
        canc = frame(line(invoice="C3", qty=-12, customer="222", when="2010-06-02"))
        assert cancelled_originals_mask(lines, canc).tolist() == [False, False]


class TestOutliers:
    def test_threshold_uses_percentile_and_minimum(self):
        df = frame(*[line(invoice=str(i), qty=10) for i in range(20)])
        assert outlier_thresholds(df)["85123A"] == max(10 * OUTLIER_MULTIPLIER, OUTLIER_MIN_QUANTITY)

    def test_single_huge_line_capped_to_threshold(self):
        rows = [line(invoice=str(i), qty=24) for i in range(40)]
        rows.append(line(invoice="big", qty=19152))
        capped, flagged = cap_outliers(frame(*rows).assign(quantity=lambda d: d["quantity"].astype("int64")))
        threshold = int(outlier_thresholds(frame(*rows))["85123A"])
        big = capped[capped["invoice"] == "big"].iloc[0]
        assert big["was_capped"]
        assert big["quantity"] == threshold
        assert big["original_quantity"] == 19152
        assert len(flagged) == 1
        assert not capped.loc[capped["invoice"] != "big", "was_capped"].any()

    def test_regular_bulk_buyer_not_flagged(self):
        # A customer who regularly orders 600 at once is normal for that product.
        rows = [line(invoice=str(i), qty=600 if i % 3 == 0 else 24) for i in range(30)]
        _, flagged = cap_outliers(frame(*rows).assign(quantity=lambda d: d["quantity"].astype("int64")))
        assert flagged.empty

    def test_capped_lines_listed_in_report(self):
        rows = [line(invoice=str(i), qty=12) for i in range(40)] + [line(invoice="big", qty=5000)]
        report = clean_sales(frame(*rows)).report
        assert report["outliers"]["lines_capped"] == 1
        assert report["outliers"]["lines"][0]["original_quantity"] == 5000
        assert report["outliers"]["units_removed_by_capping"] == 5000 - 500


class TestDescriptions:
    def test_most_frequent_description_wins(self):
        df = frame(
            line(invoice="1", desc="WHITE HANGING HEART T-LIGHT HOLDER"),
            line(invoice="2", desc="white hanging heart  t-light holder "),
            line(invoice="3", desc="CREAM HANGING HEART T-LIGHT HOLDER", when="2011-01-01"),
        )
        assert canonical_descriptions(df)["85123A"] == "WHITE HANGING HEART T-LIGHT HOLDER"

    def test_tie_broken_by_most_recent(self):
        df = frame(
            line(invoice="1", desc="OLD NAME", when="2010-01-01"),
            line(invoice="2", desc="NEW NAME", when="2011-01-01"),
        )
        assert canonical_descriptions(df)["85123A"] == "NEW NAME"

    def test_clean_lines_carry_canonical_description(self):
        result = clean_sales(
            frame(line(invoice="1", desc="A"), line(invoice="2", desc="A"), line(invoice="3", desc="B"))
        )
        assert set(result.clean["description"]) == {"A"}
