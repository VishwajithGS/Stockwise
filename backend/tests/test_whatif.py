"""What-if simulator: reproducible, follows the replay engine's rules, scenarios."""

from datetime import date, datetime, timezone

import numpy as np
import pytest

from app.services import decisions
from app.simulation import whatif
from app.simulation.engine import Arrival, DemandLine, simulate_day

KW = dict(stock=10, arrivals=[0, 0, 0, 0, 0], lead_time=2, price=10.0, unit_cost=6.0, holding_rate=0.2)


def paths(seed=1):
    return np.rint(decisions.sample_demand([8, 8, 8, 8, 0], sigma=[3, 3, 3, 3, 0], seed=seed))


def test_same_seed_same_results():
    a = whatif.run(paths(), [0, 20, 40], **KW)
    b = whatif.run(paths(), [0, 20, 40], **KW)
    assert a == b


def test_more_stock_fewer_stockouts_more_leftovers():
    r = whatif.run(paths(), [0, 20, 60], **KW)
    o = r["options"]
    assert o[0]["stockout_probability"] >= o[1]["stockout_probability"] >= o[2]["stockout_probability"]
    assert o[0]["expected_leftover_units"] <= o[1]["expected_leftover_units"] <= o[2]["expected_leftover_units"]
    assert o[2]["capital_invested"] == 60 * 6.0
    assert o[-1]["is_newsvendor"] and o[-1]["quantity"] == r["newsvendor"]["order_quantity"]
    for opt in o:
        assert sum(opt["profit_histogram"]) == pytest.approx(1.0, abs=1e-3)
        assert opt["gross_profit"]["p10"] <= opt["gross_profit"]["p90"]  # the mean can sit below p10 when profit is capped


def test_one_path_matches_the_replay_engine():
    """Same rules as simulation/engine.simulate_day: arrivals first, then demand up to stock."""
    demand = np.array([[4.0, 9.0, 3.0, 6.0]])
    q, lead = 5, 2
    got = whatif.evaluate_option(demand, q, stock=6, arrivals=[0, 0, 0, 2], lead_time=lead,
                                 price=1, unit_cost=1, holding_rate=0)
    stock, sold, lost = {1: 6}, 0, 0
    for t in range(4):
        arrivals = ([Arrival(1, 1, q)] if t == lead - 1 else []) + ([Arrival(2, 1, 2)] if t == 3 else [])
        when = datetime(2011, 1, 3 + t, 10, tzinfo=timezone.utc)
        res = simulate_day(date(2011, 1, 3 + t), stock, arrivals, [DemandLine(1, int(demand[0, t]), 1, "X", when)])
        sold += sum(f.quantity for f in res.fulfilled)
        lost += sum(x.quantity for x in res.lost)
        stock = res.end_stock
    assert got["expected_sold_units"] == sold
    assert got["expected_lost_units"] == lost
    assert got["expected_leftover_units"] == stock[1]


def test_late_order_does_not_help_within_the_period():
    r = whatif.evaluate_option(paths(), 50, **{**KW, "lead_time": 9})
    base = whatif.evaluate_option(paths(), 0, **KW)
    assert not r["arrives_in_period"]
    assert r["expected_sold_units"] == base["expected_sold_units"]


def test_holding_cost_by_hand():
    demand = np.zeros((1, 10))
    r = whatif.evaluate_option(demand, 0, stock=100, arrivals=[0] * 10, lead_time=1, price=10,
                               unit_cost=5, holding_rate=0.365)
    # 100 units x 5 x 0.365 / 365 per day x 10 days = 5.0
    assert r["holding_cost"] == pytest.approx(5.0)
    assert r["gross_profit"]["mean"] == pytest.approx(-5.0)


def test_scenarios():
    assert whatif.scenario_multiplier("pessimistic") == pytest.approx(0.8)
    assert whatif.scenario_multiplier("expected") == 1.0
    assert whatif.scenario_multiplier("optimistic") == pytest.approx(1.2)
    assert whatif.scenario_multiplier("custom", 50) == pytest.approx(1.5)
    with pytest.raises(ValueError):
        whatif.scenario_multiplier("custom")


def test_option_count_is_limited():
    with pytest.raises(ValueError):
        whatif.run(paths(), [1, 2, 3, 4, 5], **KW)
