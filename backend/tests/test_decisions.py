"""Phase 5 decision formulas, checked against hand calculations."""

import math

import numpy as np
import pytest

from app.services import decisions as d
from app.services.decisions import ReorderInputs


def spec_example(**over) -> ReorderInputs:
    base = dict(forecast_over_period=200, sigma=6, lead_time_days=3, review_period_days=7,
                service_level=0.95, current_stock=80, on_order=10)
    return ReorderInputs(**{**base, **over})


class TestReorder:
    def test_the_spec_example_by_hand(self):
        # P = 3 + 7 = 10; z(0.95) = 1.6449; SS = 1.6449 x 6 x sqrt(10) = 31.21
        # target = 200 + 31.21 = 231.21; 231.21 - 80 - 10 = 141.21 -> rounded up to 142
        b = d.reorder(spec_example())
        assert b["protection_period_days"] == 10
        assert b["z"] == pytest.approx(1.6449, abs=1e-4)
        assert b["safety_stock"] == pytest.approx(1.6448536 * 6 * math.sqrt(10), rel=1e-6)
        assert round(b["safety_stock"]) == 31
        assert b["target"] == pytest.approx(231.21, abs=0.01)
        assert b["inventory_position"] == 90
        assert b["raw_order"] == pytest.approx(141.21, abs=0.01)
        assert b["order_quantity"] == 142

    def test_service_level_moves_safety_stock(self):
        lo = d.reorder(spec_example(service_level=0.5))
        hi = d.reorder(spec_example(service_level=0.99))
        assert lo["safety_stock"] == pytest.approx(0.0, abs=1e-9)  # z(0.5) = 0
        assert lo["order_quantity"] == 110  # 200 - 90
        # z(0.99) = 2.3263 -> SS = 2.3263 x 6 x sqrt(10) = 44.14 -> 244.14 - 90 = 154.14 -> 155
        assert hi["safety_stock"] == pytest.approx(44.14, abs=0.01)
        assert hi["order_quantity"] == 155

    def test_no_spread_no_safety_stock(self):
        assert d.reorder(spec_example(sigma=0))["safety_stock"] == 0

    def test_never_negative(self):
        b = d.reorder(spec_example(current_stock=500))
        assert b["raw_order"] < 0 and b["order_quantity"] == 0

    def test_on_order_and_drafts_count(self):
        assert d.reorder(spec_example(on_order=150))["order_quantity"] == 2  # 231.21 - 230 = 1.21 -> 2
        assert d.reorder(spec_example(on_order=10, in_draft=150))["order_quantity"] == 0

    def test_exact_whole_number_is_not_rounded_up(self):
        b = d.reorder(spec_example(sigma=0, current_stock=60, on_order=0))
        assert b["raw_order"] == 140 and b["order_quantity"] == 140

    def test_service_level_bounds(self):
        with pytest.raises(ValueError):
            d.reorder(spec_example(service_level=1.0))
        with pytest.raises(ValueError):
            d.z_value(0)

    def test_service_level_below_half_has_no_negative_safety_stock(self):
        assert d.safety_stock(0.3, 6, 10) == 0.0

    def test_lead_time_rounds_up(self):
        assert d.lead_time_days(6.0) == 6
        assert d.lead_time_days(6.2) == 7
        assert d.lead_time_days(0) == 1

    def test_reorder_point(self):
        # demand over 3 days = 60; SS over 3 days = 1.6449 x 6 x sqrt(3) = 17.09
        assert d.reorder_point(60, 6, 3, 0.95) == pytest.approx(77.09, abs=0.01)

    def test_explanation_reads_from_the_breakdown(self):
        text = d.explain_reorder(d.reorder(spec_example()), drivers=["Recent weeks were quiet."])
        assert text.startswith("Order 142 units: forecast demand over the next 10 days (3-day lead time + 7-day review) is 200")
        assert "safety stock for 95% service is 31 (1.64 × 6.0 × √10)" in text
        assert "80 in stock and 10 on order" in text and "141.2, rounded up to 142" in text
        assert text.endswith("Main forecast drivers: Recent weeks were quiet.")

    def test_explanation_names_the_fallback(self):
        b = d.reorder(spec_example(demand_source=d.DEMAND_MOVING_AVERAGE))
        assert "28-day moving average" in d.explain_reorder(b)
        assert d.explain_reorder(d.reorder(spec_example(current_stock=900))).startswith("No order needed")


class TestSampling:
    def test_reproducible_with_a_seed(self):
        a = d.sample_demand([10, 10, 0], [5, 5, 0], [15, 15, 0], seed=7)
        b = d.sample_demand([10, 10, 0], [5, 5, 0], [15, 15, 0], seed=7)
        assert np.array_equal(a, b)
        assert not np.array_equal(a, d.sample_demand([10, 10, 0], [5, 5, 0], [15, 15, 0], seed=8))

    def test_reproduces_the_quantiles_and_closed_days(self):
        s = d.sample_demand([100, 0], [60, 0], [180, 0], n=200_000, rho=0.0)
        assert np.quantile(s[:, 0], [0.1, 0.5, 0.9]) == pytest.approx([60, 100, 180], rel=0.02)
        assert (s[:, 1] == 0).all()  # a closed day
        assert (s >= 0).all()

    def test_correlation_widens_totals(self):
        kw = dict(p50=[10] * 10, sigma=3.0, n=50_000)
        independent = d.sample_demand(**kw, rho=0.0).sum(axis=1).std()
        linked = d.sample_demand(**kw, rho=0.5).sum(axis=1).std()
        assert independent == pytest.approx(3 * math.sqrt(10), rel=0.05)
        # var = n s^2 (1 + (n-1) rho) = 10 x 9 x 5.5 -> std 22.2
        assert linked == pytest.approx(math.sqrt(10 * 9 * 5.5), rel=0.05)


class TestStockout:
    def test_no_demand_no_risk(self):
        assert d.stockout_probability(np.zeros((100, 5)), stock=0)["probability"] == 0.0

    def test_no_stock_and_certain_demand(self):
        assert d.stockout_probability(np.full((100, 3), 2.0), stock=0)["probability"] == 1.0

    def test_demand_equal_to_stock_is_not_a_stockout(self):
        assert d.stockout_probability(np.full((10, 2), 5.0), stock=10)["probability"] == 0.0

    def test_arrival_before_the_demand_prevents_it(self):
        demand = np.array([[0.0, 0.0, 8.0]])
        assert d.stockout_probability(demand, stock=5)["probability"] == 1.0
        assert d.stockout_probability(demand, stock=5, arrivals=[0, 0, 3])["probability"] == 0.0  # arrives first
        assert d.stockout_probability(demand, stock=5, arrivals=[0, 0, 2])["expected_lost_units"] == pytest.approx(1.0)

    def test_closed_days_need_no_stock(self):
        paths = d.sample_demand([0, 0, 0], [0, 0, 0], [0, 0, 0])
        assert d.stockout_probability(paths, stock=0)["probability"] == 0.0

    def test_half_the_paths(self):
        demand = np.array([[3.0], [7.0]] * 50)
        assert d.stockout_probability(demand, stock=5)["probability"] == 0.5

    def test_risk_thresholds(self):
        assert d.risk_level(0.5) == "HIGH"
        assert d.risk_level(0.4999) == "MEDIUM"
        assert d.risk_level(0.2) == "MEDIUM"
        assert d.risk_level(0.1999) == "LOW"

    def test_days_of_cover(self):
        assert d.days_of_cover(100, 20) == 5
        assert d.days_of_cover(100, 0) is None


class TestDeadStock:
    RULES = [
        {"antecedent_ids": [1], "consequent_ids": [2], "lift": 3.0, "confidence": 0.4, "support": 0.02},
        {"antecedent_ids": [3], "consequent_ids": [1], "lift": 5.0, "confidence": 0.3, "support": 0.01},
        {"antecedent_ids": [1], "consequent_ids": [4], "lift": 9.0, "confidence": 0.5, "support": 0.01},
        {"antecedent_ids": [1, 2], "consequent_ids": [3], "lift": 20.0, "confidence": 0.9, "support": 0.01},
    ]

    def test_fast_sellers_are_the_top_fifth(self):
        units = {i: float(i) for i in range(1, 11)} | {99: 0.0}
        assert d.fast_sellers(units) == {9, 10}
        assert d.fast_sellers({}) == set()

    def test_partner_is_the_strongest_fast_seller_either_way(self):
        # Product 4 has the highest lift but is not a fast seller; 3 -> 1 counts in reverse;
        # the 2-item rule is ignored.
        p = d.bundle_partner(1, self.RULES, fast={2, 3})
        assert p["product_id"] == 3 and p["lift"] == 5.0
        assert d.bundle_partner(1, self.RULES, fast={2})["product_id"] == 2
        assert d.bundle_partner(1, self.RULES, fast=set()) is None

    def test_actions(self):
        assert d.dead_stock_action("DEAD", {"product_id": 2}) == "BUNDLE"
        assert d.dead_stock_action("DEAD", None) == "DISCOUNT"
        assert d.dead_stock_action("OVERSTOCKED", None) == "STOP_REORDERING"
        assert d.dead_stock_action("HEALTHY", None) is None

    def test_excess(self):
        assert d.excess_units(100, 30) == 70
        assert d.excess_units(10, 30) == 0


class TestNewsvendor:
    def test_critical_ratio_by_hand(self):
        # Cu = 10 - 6 = 4; Co = 6 x 0.2 x 30 / 365 = 0.0986 -> 4 / 4.0986 = 0.976
        co = d.holding_cost_per_unit(6, 0.20, 30)
        assert co == pytest.approx(0.09863, abs=1e-5)
        assert d.critical_ratio(10, 6, co) == pytest.approx(0.97594, abs=1e-5)

    def test_critical_ratio_edges(self):
        assert d.critical_ratio(5, 6, 1) == 0.0  # selling at a loss: never stock up
        assert d.critical_ratio(10, 6, 0) == 1.0
        assert d.critical_ratio(10, 6, 4) == 0.5

    def test_quantity_is_the_quantile_minus_stock(self):
        totals = np.arange(1, 101, dtype=float)  # 1..100
        assert d.newsvendor_quantity(0.5, totals, available=20)["order_quantity"] == 31  # q50 'higher' = 51
        assert d.newsvendor_quantity(0.9, totals, available=0)["order_quantity"] == 91
        assert d.newsvendor_quantity(0.5, totals, available=500)["order_quantity"] == 0
        assert d.newsvendor_quantity(0.0, totals, available=0)["order_quantity"] == 0


def test_stockout_explanation_wording():
    out = d.explain_stockout(1.0, "HIGH", 0, 9, 0.0)
    assert out.startswith("High stockout risk: out of stock") and "0.0 days" not in out
    some = d.explain_stockout(0.35, "MEDIUM", 40, 5, 3.2, arriving=10)
    assert "35% of 2,000" in some and "40 units in stock, with 10 more arriving" in some and "3.2 days" in some
