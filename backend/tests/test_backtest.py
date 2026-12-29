"""Strategy backtesting engine (Phase 6): pure tests, no database."""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from app.ml import walk_forward as wf
from app.ml.calendar import planned_closed
from app.services import decisions
from app.simulation import backtest as bt
from app.simulation.engine import DemandLine
from tests.forecast_helpers import FAST_CONFIG, synthetic_daily

D0 = date(2010, 1, 4)  # history starts here (a Monday)


def line(pid: int, day: date, qty: int, price: str = "3.00", hour: int = 10) -> DemandLine:
    return DemandLine(pid, qty, Decimal(price), f"I-{pid}-{day}-{hour}",
                      datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc))


def history(daily: dict[int, dict[date, int]], last: date, closed=()) -> bt.DemandHistory:
    lines = [line(pid, d, q) for pid, days in daily.items() for d, q in days.items() if q]
    return bt.DemandHistory(lines, daily.keys(), D0, last, closed)


def flat(pid: int, start: date, end: date, qty: int) -> dict[date, int]:
    return {start + timedelta(days=i): qty for i in range((end - start).days + 1)}


class NoOrders(bt.Strategy):
    name = "NONE"

    def order_quantity(self, r):
        return 0


def config(tuning: bt.Period, test: bt.Period, **kw) -> bt.BacktestConfig:
    return bt.BacktestConfig(tuning=tuning, test=test, **kw)


# 90 days of 1 unit a day before the period gives a starting stock of ceil(14 x 90 / 90) = 14.
P_START = D0 + timedelta(days=90)
PERIOD = bt.Period(P_START, P_START + timedelta(days=2))


class TestMetricsByHand:
    def _history(self):
        days = flat(1, D0, P_START - timedelta(days=1), 1)
        days.update({P_START: 10, P_START + timedelta(days=1): 10, P_START + timedelta(days=2): 10})
        return history({1: days}, PERIOD.end)

    def test_no_orders(self):
        p = bt.ProductSpec(1, unit_cost=1.0, unit_price=3.0)
        cfg = config(bt.Period(D0 + timedelta(days=90), D0 + timedelta(days=91)), bt.Period(PERIOD.end + timedelta(days=1), PERIOD.end + timedelta(days=2)))
        r = bt.run_strategy(NoOrders({}), [p], self._history(), PERIOD, cfg).products[1]
        # day 1: 14 in stock, sell 10 -> 4; day 2: sell 4, lose 6 -> 0; day 3: lose 10.
        assert r.starting_stock == 14
        assert r.stock == [4, 0, 0] and r.lost == [0, 6, 10]
        assert (r.units_demanded, r.units_sold, r.units_lost) == (30, 14, 16)
        assert r.fill_rate == pytest.approx(14 / 30)
        assert r.stockout_days == 2
        assert r.revenue == pytest.approx(42.0)
        assert r.lost_revenue == pytest.approx(48.0)
        assert r.lost_margin == pytest.approx(32.0)  # 16 x (3 - 1)
        assert r.holding_cost == pytest.approx(4 * 1.0 * 0.20 / 365)
        assert r.avg_inventory_units == pytest.approx(4 / 3)
        assert r.orders == 0 and r.ordering_cost == 0
        assert r.total_cost == pytest.approx(32.0 + 4 * 0.20 / 365)
        assert (r.cycles_with_demand, r.cycles_without_stockout, r.service_level_achieved) == (1, 0, 0.0)

    def test_fixed_threshold_orders_and_delivery(self):
        days = flat(1, D0, P_START - timedelta(days=1), 1)  # base rate 1 unit a day
        days.update({P_START: 10, P_START + timedelta(days=1): 3, P_START + timedelta(days=2): 3})
        h = history({1: days}, PERIOD.end)
        p = bt.ProductSpec(1, unit_cost=1.0, unit_price=3.0, lead_time_mean=2, lead_time_std=0)
        cfg = config(bt.Period(P_START, P_START + timedelta(days=1)), bt.Period(PERIOD.end + timedelta(days=1), PERIOD.end + timedelta(days=2)),
                     costs=bt.CostSettings(ordering_cost=20.0))
        r = bt.run_strategy(bt.FixedThreshold({"s_days": 5, "q_days": 10}), [p], h, PERIOD, cfg).products[1]
        # 14 - 10 = 4 <= s=5: order Q=10 (lead 2, arrives day 3); day 2: 1 + 10 on order > 5; day 3: 1 + 10 - 3 = 8.
        assert r.stock == [4, 1, 8]
        assert r.ordered == [10, 0, 0]
        assert r.orders == 1 and r.ordering_cost == 20.0
        assert r.units_lost == 0 and r.fill_rate == 1.0
        assert r.total_cost == pytest.approx(20.0 + (4 + 1 + 8) * 0.20 / 365)


class TestTotals:
    def test_rates_recomputed_from_sums(self):
        a = bt.ProductResult(1, [1], [0], [0], units_demanded=10, units_sold=10, cycles_with_demand=1, cycles_without_stockout=1)
        b = bt.ProductResult(2, [0], [5], [0], units_demanded=30, units_sold=25, units_lost=5, cycles_with_demand=3,
                             cycles_without_stockout=1, lost_margin=7.5, holding_cost=1.0, orders=2, ordering_cost_each=4.0)
        t = bt.totals([a, b])
        assert t["fill_rate"] == pytest.approx(35 / 40)
        assert t["service_level_achieved"] == pytest.approx(2 / 4)
        assert t["stockout_days"] == 1
        assert t["total_cost"] == pytest.approx(1.0 + 7.5 + 8.0)


class TestSharedRules:
    def test_starting_stock_is_the_phase_2a_rule(self):
        assert bt.starting_stock(90) == 14
        assert bt.starting_stock(91) == 15  # ceil(14 x 91 / 90) = ceil(14.16)
        assert bt.starting_stock(0) == 0

    def test_lead_time_draws_are_fixed_per_product_and_order_number(self):
        a = [bt.draw_lead_time(42, 7, k, 6.0, 2.0) for k in range(20)]
        b = [bt.draw_lead_time(42, 7, k, 6.0, 2.0) for k in range(20)]
        assert a == b and min(a) >= 1 and len(set(a)) > 1
        assert bt.draw_lead_time(42, 7, 0, 6.0, 0.0) == 6

    def test_review_days(self):
        p = bt.ProductSpec(1, 1, 2, review_period_days=7)
        period = bt.Period(date(2010, 3, 1), date(2010, 3, 22))
        assert bt.review_days([p], period) == [date(2010, 3, 1), date(2010, 3, 8), date(2010, 3, 15), date(2010, 3, 22)]


class TestNoFutureData:
    def test_history_view_refuses_later_days(self):
        h = history({1: flat(1, D0, D0 + timedelta(days=30), 2)}, D0 + timedelta(days=30))
        v = h.view(D0 + timedelta(days=10))
        assert v.units(1, D0, D0 + timedelta(days=10)) == 22
        with pytest.raises(bt.FutureDataError):
            v.units(1, D0, D0 + timedelta(days=11))
        with pytest.raises(bt.FutureDataError):
            v.last_open_days(1, 5, until=D0 + timedelta(days=11))

    def test_last_open_days_skip_closed_days(self):
        days = {D0 + timedelta(days=i): i + 1 for i in range(10)}
        h = history({1: days}, D0 + timedelta(days=9), closed=[D0 + timedelta(days=8)])
        got = h.view(D0 + timedelta(days=9)).last_open_days(1, 3)
        assert list(got) == [7, 8, 10]  # day 9 (value 9) was closed

    def test_a_strategy_that_peeks_is_stopped(self):
        class Peek(bt.Strategy):
            name = "PEEK"

            def order_quantity(self, r):
                r.history.units(r.product.product_id, r.today, r.today + timedelta(days=1))
                return 0

        h = history({1: flat(1, D0, PERIOD.end + timedelta(days=5), 1)}, PERIOD.end + timedelta(days=5))
        cfg = config(PERIOD, bt.Period(PERIOD.end + timedelta(days=1), PERIOD.end + timedelta(days=2)))
        with pytest.raises(bt.FutureDataError):
            bt.run_strategy(Peek({}), [bt.ProductSpec(1, 1, 2)], h, PERIOD, cfg)

    @pytest.mark.parametrize("made, trained", [(1, 0), (0, 1)])
    def test_a_forecast_from_the_future_is_refused(self, made, trained):
        h = history({1: flat(1, D0, PERIOD.end + timedelta(days=5), 1)}, PERIOD.end + timedelta(days=5))
        cfg = config(PERIOD, bt.Period(PERIOD.end + timedelta(days=1), PERIOD.end + timedelta(days=2)))

        def provider(today):
            return bt.ForecastSet(forecast_day=today + timedelta(days=made),
                                  model_cutoff=today + timedelta(days=made + trained), p50={1: [1.0] * 30}, sigma={1: 0.5})

        with pytest.raises(bt.FutureDataError):
            bt.run_strategy(bt.MLOrderUpTo({"service_level": 0.9}, provider), [bt.ProductSpec(1, 1, 2)], h, PERIOD, cfg)

    def test_tuning_ignores_test_period_demand(self):
        tuning = bt.Period(date(2010, 4, 5), date(2010, 6, 6))
        test = bt.Period(date(2010, 6, 7), date(2010, 7, 18))
        rng = np.random.default_rng(1)
        base = {pid: {D0 + timedelta(days=i): int(rng.poisson(5 * pid)) for i in range((test.end - D0).days + 1)}
                for pid in (1, 2)}
        boosted = {pid: {d: (q * 10 if d >= test.start else q) for d, q in days.items()} for pid, days in base.items()}
        products = [bt.ProductSpec(1, 1, 2.5, lead_time_mean=4, lead_time_std=1),
                    bt.ProductSpec(2, 1, 2.5, lead_time_mean=6, lead_time_std=1)]
        cfg = config(tuning, test, fixed_grid=bt.FIXED_GRID[:6], service_levels=(0.8, 0.95))
        none = lambda day: None  # noqa: E731
        a = bt.run_backtest(products, history(base, test.end), cfg, none)
        b = bt.run_backtest(products, history(boosted, test.end), cfg, none)
        for n in bt.STRATEGIES:
            assert a.tuning[n]["chosen"] == b.tuning[n]["chosen"]
            assert a.tuning[n]["totals"] == b.tuning[n]["totals"]
            assert a.test[n].totals["units_demanded"] * 9 < b.test[n].totals["units_demanded"]


class TestIdenticalSetup:
    def _setup(self):
        tuning = bt.Period(date(2010, 4, 5), date(2010, 5, 30))
        test = bt.Period(date(2010, 5, 31), date(2010, 7, 11))
        days = {}
        d = D0
        while d <= test.end:
            if not planned_closed(d):
                days[d] = 10
            d += timedelta(days=1)
        closed = [D0 + timedelta(days=i) for i in range((test.end - D0).days + 1) if planned_closed(D0 + timedelta(days=i))]
        h = history({1: days, 2: {k: v * 2 for k, v in days.items()}}, test.end, closed)
        products = [bt.ProductSpec(1, 1, 3, lead_time_mean=3, lead_time_std=1.5),
                    bt.ProductSpec(2, 1, 3, lead_time_mean=5, lead_time_std=2)]
        return tuning, test, h, products

    def test_every_strategy_sees_the_same_demand(self):
        tuning, test, h, products = self._setup()
        out = bt.run_backtest(products, h, config(tuning, test, fixed_grid=bt.FIXED_GRID[:4], service_levels=(0.9,)),
                              lambda day: None)
        for p in products:
            seen = {out.test[n].products[p.product_id].units_demanded for n in bt.STRATEGIES}
            assert seen == {int(h.units_demanded(p.product_id, test))}

    def test_same_orders_give_identical_results(self):
        """ML with forecasts equal to the moving average places the same orders, gets the
        same lead-time draws and so ends with exactly the same results."""
        tuning, test, h, products = self._setup()

        def provider(today):
            p50 = {p.product_id: [0.0 if planned_closed(today + timedelta(days=i + 1)) else 10.0 * p.product_id
                                  for i in range(30)] for p in products}
            return bt.ForecastSet(today, today, p50, {p.product_id: 0.0 for p in products})

        cfg = config(tuning, test)
        ma = bt.run_strategy(bt.MovingAverageOrderUpTo({"service_level": 0.95}), products, h, test, cfg)
        ml = bt.run_strategy(bt.MLOrderUpTo({"service_level": 0.95}, provider), products, h, test, cfg)
        for p in products:
            assert ma.products[p.product_id].metrics() == ml.products[p.product_id].metrics()
            assert ma.products[p.product_id].stock == ml.products[p.product_id].stock
        assert ml.notes == {"ml_reviews": 2 * len(bt.review_days(products, test)), "fallback_reviews": 0}


class TestOrderUpTo:
    def test_moving_average_strategy_is_the_phase_5_formula(self):
        values = [8, 12, 10, 9, 11, 10, 14, 6] * 4  # 32 open days; the last 28 are used
        days = {}
        d, i = D0, 0
        while i < len(values):
            if not planned_closed(d):
                days[d] = values[i]
                i += 1
            d += timedelta(days=1)
        today = max(days)
        closed = [D0 + timedelta(days=k) for k in range((today - D0).days + 1) if planned_closed(D0 + timedelta(days=k))]
        h = history({1: days}, today, closed)
        p = bt.ProductSpec(1, 1, 2, review_period_days=7, lead_time_mean=2.4)
        r = bt.Review(p, today, stock=20, on_order=5, history=h.view(today))
        q = bt.MovingAverageOrderUpTo({"service_level": 0.95}).order_quantity(r)
        last = np.array(values[-28:], dtype=float)
        mean, std = last.mean(), last.std(ddof=1)
        P = 3 + 7  # ceil(2.4) + 7
        open_days = sum(not planned_closed(today + timedelta(days=k)) for k in range(1, P + 1))
        expected = math.ceil(mean * open_days + 1.6448536 * std * math.sqrt(P) - 25)
        assert q == expected

    def test_ml_strategy_uses_p50_over_the_protection_period_and_sigma(self):
        today = date(2010, 6, 7)
        h = history({1: flat(1, D0, today, 0)}, today)
        p = bt.ProductSpec(1, 1, 2, review_period_days=7, lead_time_mean=3)
        fs = bt.ForecastSet(today, today - timedelta(days=1), {1: [5.0] * 30}, {1: 6.0})
        q = bt.MLOrderUpTo({"service_level": 0.95}, lambda d: fs).order_quantity(bt.Review(p, today, 30, 10, h.view(today)))
        b = decisions.reorder(decisions.ReorderInputs(50.0, 6.0, 3, 7, 0.95, 30, 10))
        # p50 5/day over P = 3 + 7 days = 50; safety stock 1.645 x 6 x sqrt(10) = 31.2; position 40 -> 42
        assert q == b["order_quantity"] == math.ceil(50 + 1.6448536 * 6 * math.sqrt(10) - 40) == 42

    def test_ml_falls_back_to_the_moving_average_without_a_forecast(self):
        today = date(2010, 6, 7)
        h = history({1: flat(1, D0, today, 4)}, today)
        p = bt.ProductSpec(1, 1, 2)
        s = bt.MLOrderUpTo({"service_level": 0.9}, lambda d: bt.ForecastSet(today, today, {}, {}))
        r = bt.Review(p, today, 0, 0, h.view(today))
        assert s.order_quantity(r) == bt.MovingAverageOrderUpTo({"service_level": 0.9}).order_quantity(r)
        assert s.fallback_reviews == 1


class TestForecastSet:
    def test_over_uses_targets_after_today_and_fills_the_tail(self):
        fs = bt.ForecastSet(date(2010, 6, 7), date(2010, 6, 7), {1: [1.0, 2.0, 3.0]}, {1: 0.0})
        assert fs.over(1, date(2010, 6, 7), 2) == 3.0
        assert fs.over(1, date(2010, 6, 8), 2) == 5.0  # made yesterday: skip the day that has passed
        assert fs.over(2, date(2010, 6, 7), 2) is None


class TestTuningAndText:
    def test_grid_edge(self):
        grid = [{"service_level": s} for s in (0.8, 0.9, 0.99)]
        assert bt.at_grid_edge({"service_level": 0.99}, grid)
        assert not bt.at_grid_edge({"service_level": 0.9}, grid)

    def test_summary_text_uses_the_numbers(self):
        t = {
            bt.FIXED_THRESHOLD: {"total_cost": 300.0, "holding_cost": 100.0, "lost_margin": 150.0, "ordering_cost": 50.0,
                                 "orders": 5, "fill_rate": 0.9, "stockout_days": 12, "avg_inventory_value": 900.0},
            bt.MA_ORDER_UP_TO: {"total_cost": 200.0, "holding_cost": 60.0, "lost_margin": 40.0, "ordering_cost": 100.0,
                                "orders": 10, "fill_rate": 0.95, "stockout_days": 6, "avg_inventory_value": 500.0},
            bt.ML_ORDER_UP_TO: {"total_cost": 150.0, "holding_cost": 50.0, "lost_margin": 20.0, "ordering_cost": 80.0,
                                "orders": 8, "fill_rate": 0.97, "stockout_days": 3, "avg_inventory_value": 400.0},
        }
        rows = [{"product_id": 1, "ml_saving_vs_ma": 40.0}, {"product_id": 2, "ml_saving_vs_ma": -10.0}]
        text = bt.summary_text(t, bt.Period(date(2010, 3, 1), date(2010, 12, 23)),
                               bt.Period(date(2011, 1, 4), date(2011, 12, 9)), 2, rows, {1: "Mug", 2: "Bag"})
        assert "ML order-up-to had the lowest total inventory cost: £150" in text
        assert "£50 (25%) less than moving-average order-up-to (£200)" in text
        assert "£150 (50%) less than the fixed threshold (£300)" in text
        assert "1 of 2 products" in text and "Mug (£40 less)" in text and "Bag (£10 more)" in text

        inr = bt.summary_text(t, bt.Period(date(2010, 3, 1), date(2010, 12, 23)),
                              bt.Period(date(2011, 1, 4), date(2011, 12, 9)), 2, rows, {1: "Mug", 2: "Bag"},
                              currency="INR")
        assert "₹150" in inr and "Mug (₹40 less)" in inr and "£" not in inr
        assert bt._money(1234.4, "AED") == "AED 1,234"


class TestWalkForward:
    def test_retrain_day_grid(self):
        assert wf.retrain_day(date(2010, 3, 1), 7) == date(2010, 3, 1)  # a Monday on the grid
        assert wf.retrain_day(date(2010, 3, 3), 7) == date(2010, 3, 1)
        assert (wf.retrain_day(date(2010, 3, 3), 28) - wf.RETRAIN_EPOCH).days % 28 == 0

    def test_forecasts_ignore_rows_after_the_forecast_day(self):
        """Scaling all demand after day D by 100 changes nothing in the forecast made on D."""
        from app.ml.features import add_state_features, build_panel

        daily, closed = synthetic_daily(date(2009, 12, 1), date(2010, 8, 31), {1: "fast", 2: "slow", 3: "intermittent"})
        day = date(2010, 6, 7)
        future = daily.copy()
        future.loc[pd.to_datetime(future["day"]) > pd.Timestamp(day), "units"] *= 100

        def sets(d):
            state = add_state_features(build_panel(d, closed, date(2010, 8, 31)))
            return wf.WalkForward(state, 28, FAST_CONFIG).forecast(day)

        a, b = sets(daily), sets(future)
        assert a.model_cutoff == b.model_cutoff == wf.retrain_day(day, 28) <= day
        assert a.p50.keys() == b.p50.keys() and a.p50
        for pid in a.p50:
            np.testing.assert_allclose(a.p50[pid], b.p50[pid])
            assert a.sigma[pid] == pytest.approx(b.sigma[pid])

    def test_payload_round_trip(self):
        fs = bt.ForecastSet(date(2010, 6, 7), date(2010, 6, 1), {3: [1.0, 2.5]}, {3: 0.7})
        back = wf.from_payload(fs.forecast_day, fs.model_cutoff, wf.to_payload(fs))
        assert list(back.p50[3]) == [1.0, 2.5] and back.sigma == {3: 0.7}
