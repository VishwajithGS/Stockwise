"""Inventory health formulas and classification (pure, no database)."""

import pytest

from app.services import inventory_health as h
from app.services.inventory_health import HealthInputs, HealthStatus


def inputs(**over) -> HealthInputs:
    base = dict(
        current_stock=100,
        units_sold_recent=56,  # 2 a day over 28 open days
        recent_open_days=28,
        demand_dead_window=200,
        lead_time_days=5.0,
        review_period_days=7,
        units_sold_turnover=180,
        avg_stock_turnover=90.0,
        turnover_days=90,
    )
    base.update(over)
    return HealthInputs(**base)


class TestFormulas:
    def test_avg_daily_sales_per_open_day(self):
        assert h.avg_daily_sales(56, 28) == 2.0
        assert h.avg_daily_sales(10, 0) == 0.0

    def test_days_of_cover(self):
        assert h.days_of_cover(100, 2.0) == 50.0
        assert h.days_of_cover(0, 2.0) == 0.0
        assert h.days_of_cover(100, 0.0) is None

    def test_sell_through(self):
        assert h.sell_through(25, 75) == 0.25
        assert h.sell_through(0, 0) is None
        assert h.sell_through(10, 0) == 1.0

    def test_turnover_is_annualised_units_over_average_stock(self):
        # 180 units over 90 days with 90 on hand on average: 2x per 90 days, ~8.1x a year.
        assert h.turnover_ratio(180, 90.0, 90) == pytest.approx(180 / 90 * 365 / 90)

    def test_turnover_needs_enough_days_and_stock(self):
        assert h.turnover_ratio(10, 5.0, h.MIN_TURNOVER_DAYS - 1) is None
        assert h.turnover_ratio(10, 5.0, h.MIN_TURNOVER_DAYS) is not None
        assert h.turnover_ratio(10, 0.0, 90) is None
        assert h.turnover_ratio(10, None, 90) is None

    def test_reorder_horizon(self):
        assert h.reorder_horizon(5.5, 7) == 12.5
        assert h.reorder_horizon(-1, 7) == 7


class TestClassify:
    def test_healthy(self):
        # 100 units at 2/day = 50 days of cover: above 5 + 7, below 90.
        assert h.classify(inputs()) == HealthStatus.HEALTHY

    def test_dead_when_no_demand_in_the_dead_window(self):
        assert h.classify(inputs(demand_dead_window=0, units_sold_recent=0)) == HealthStatus.DEAD

    def test_dead_wins_even_with_no_stock(self):
        assert h.classify(inputs(demand_dead_window=0, current_stock=0, units_sold_recent=0)) == HealthStatus.DEAD

    def test_lost_demand_keeps_a_product_alive(self):
        # Nothing sold (out of stock) but lost demand counted in the dead window.
        i = inputs(current_stock=0, units_sold_recent=0, demand_dead_window=30)
        assert h.classify(i) == HealthStatus.LOW

    def test_low_when_out_of_stock(self):
        assert h.classify(inputs(current_stock=0)) == HealthStatus.LOW

    @pytest.mark.parametrize(
        ("stock", "expected"),
        [
            (23, HealthStatus.LOW),  # 11.5 days < 12
            (24, HealthStatus.HEALTHY),  # exactly 12 days: not below the horizon
            (180, HealthStatus.HEALTHY),  # exactly 90 days: not above
            (182, HealthStatus.OVERSTOCKED),  # 91 days
        ],
    )
    def test_cover_boundaries(self, stock, expected):
        assert h.classify(inputs(current_stock=stock)) == expected

    def test_lead_time_and_review_period_set_the_low_threshold(self):
        # 40 days of cover: healthy with a 12-day horizon, low with a 45-day one.
        assert h.classify(inputs(current_stock=80)) == HealthStatus.HEALTHY
        assert h.classify(inputs(current_stock=80, lead_time_days=38, review_period_days=7)) == HealthStatus.LOW

    def test_stock_without_recent_sales_is_overstocked(self):
        i = inputs(units_sold_recent=0, demand_dead_window=15, current_stock=10)
        assert h.classify(i) == HealthStatus.OVERSTOCKED

    def test_thresholds_describe_every_status(self):
        t = h.thresholds()
        assert set(t["rules"]) == {s.value for s in HealthStatus}
        assert t["recent_open_days"] == 28 and t["dead_open_days"] == 90
