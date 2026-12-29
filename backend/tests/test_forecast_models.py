"""Forecasting models, the training pipeline and the offline evaluation (pure, no DB)."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.ml import calendar, evaluate
from app.ml import forecast as fc
from app.ml.features import add_state_features, build_panel
from tests.forecast_helpers import FAST_CONFIG, synthetic_daily

D = pd.Timestamp
END = date(2011, 3, 31)
CUT = date(2011, 2, 14)


@pytest.fixture(scope="module")
def state():
    daily, closed = synthetic_daily(date(2010, 6, 1), END, {1: "fast", 2: "slow", 3: "intermittent", 4: "constant"})
    return add_state_features(build_panel(daily, closed, END))


@pytest.fixture(scope="module")
def bundle(state):
    return fc.fit(state, CUT, FAST_CONFIG)


@pytest.fixture(scope="module")
def prediction(bundle, state):
    return fc.predict(bundle, state, CUT, 30, FAST_CONFIG)


# ---------- metrics ----------


def test_metrics():
    m = fc.metrics_from_sums(fc.error_sums(pd.Series([10, 0, 30]), pd.Series([12, 2, 20])))
    assert m["wape"] == pytest.approx((2 + 2 + 10) / 40)
    assert m["mae"] == pytest.approx(14 / 3, abs=1e-4)  # rounded to 4 places
    assert m["bias"] == pytest.approx((2 + 2 - 10) / 40)
    combined = fc.add_sums(fc.error_sums(pd.Series([10]), pd.Series([12])), fc.error_sums(pd.Series([30]), pd.Series([20])))
    assert fc.metrics_from_sums(combined)["wape"] == pytest.approx(12 / 40)
    assert fc.metrics_from_sums(fc.error_sums(pd.Series([0.0]), pd.Series([1.0])))["wape"] is None


def test_weekly_wape_sums_each_week_first():
    rows = pd.DataFrame({"fold": 1, "product_id": 1, "lead": [1, 2, 8, 9], "y_units": [10, 0, 0, 10], "p": [0, 10, 10, 0]})
    assert fc.weekly_wape(rows, "p") == 0  # each week's total is right
    assert fc.wape(rows["y_units"], rows["p"]) == 2  # every single day is wrong


# ---------- baselines and groups ----------


def test_baselines_use_only_the_past(state):
    origin = fc.last_rows(state, CUT)
    targets = fc.target_days(origin["product_id"], CUT, 14)
    t = fc.candidate_forecasts(state, CUT, targets, {})
    row = t[(t["product_id"] == 1)].iloc[0]
    assert row["moving_average"] == pytest.approx(origin.loc[origin["product_id"] == 1, "mean_28"].iloc[0])
    lookup = state.set_index(["product_id", "day"])["units"]
    for r in t[t["product_id"] == 1].itertuples():
        # Same weekday, 7k days earlier, never after the origin.
        k = -(-r.h // 7)
        candidates = [r.target_day - timedelta(days=7 * (k + e)) for e in range(4)]
        expected = next((lookup.get((1, c)) for c in candidates if (1, c) in lookup.index), None)
        if expected is not None:
            assert r.seasonal_naive == expected
        assert all(c <= r.day for c in candidates)


def test_groups(state):
    rows = fc.last_rows(state, CUT)
    groups = dict(zip(rows["product_id"], fc.classify(rows, FAST_CONFIG)))
    assert groups[1] == "fast" and groups[2] == "slow" and groups[3] == "intermittent"
    young = rows.assign(history=5)
    assert set(fc.classify(young, FAST_CONFIG)) == {"new"}


# ---------- the pipeline ----------


class TestPrediction:
    def test_shape_and_horizon(self, prediction):
        assert prediction.groupby("product_id").size().eq(30).all()
        first = D(CUT) + pd.Timedelta(days=1)
        assert prediction["target_day"].min() == first
        assert prediction["lead"].between(1, 30).all()

    def test_non_negative_and_ordered(self, prediction):
        assert (prediction["p10"] >= 0).all()
        assert (prediction["p10"] <= prediction["p50"]).all()
        assert (prediction["p50"] <= prediction["p90"]).all()

    def test_closed_days_are_zero(self, prediction):
        closed = prediction["target_day"].map(lambda d: calendar.planned_closed(d.date()))
        assert closed.any()
        assert (prediction.loc[closed, ["p10", "p50", "p90"]] == 0).all().all()
        assert (prediction.loc[~closed, "p90"] > 0).any()

    def test_selection_and_metrics_recorded(self, bundle):
        assert bundle.cutoff == CUT
        assert bundle.objective in FAST_CONFIG.objectives
        assert set(bundle.model_for_group) == set(fc.GROUPS)
        assert bundle.model_for_group["new"] == "moving_average"
        assert bundle.metrics["selection_metric"] == "weekly_wape"
        for g in ("fast", "slow", "intermittent"):
            info = bundle.metrics["groups"][g]
            assert info["selected"] == min(
                (m for m in info["validation"]), key=lambda m: info["validation"][m]["weekly_wape"]
            )
        assert all(v >= 0 for v in bundle.error_std.values())

    def test_constant_demand_falls_back_to_a_baseline(self):
        daily, closed = synthetic_daily(date(2010, 6, 1), END, {7: "constant", 8: "constant"})
        s = add_state_features(build_panel(daily, closed, END))
        b = fc.fit(s, CUT, FAST_CONFIG)
        # The moving average is exact for constant demand; LightGBM can at best tie it.
        assert b.model_for_group["slow"] in fc.BASELINES


class TestNoLeakage:
    def test_future_rows_change_nothing(self, state, bundle, prediction):
        shocked = state.copy()
        later = shocked["day"] > D(CUT)
        for col in ("units", "mean_7", "mean_28", "lag_1", "level_90", "sba"):
            shocked.loc[later, col] = shocked.loc[later, col] * 50 + 999
        b2 = fc.fit(shocked, CUT, FAST_CONFIG)
        p2 = fc.predict(b2, shocked, CUT, 30, FAST_CONFIG)
        assert b2.model_for_group == bundle.model_for_group
        assert b2.metrics["groups"] == bundle.metrics["groups"]
        np.testing.assert_allclose(p2["p50"], prediction["p50"])
        np.testing.assert_allclose(p2["p90"], prediction["p90"])

    def test_inner_validation_stays_before_the_cutoff(self, bundle):
        origins = [D(CUT) - pd.Timedelta(days=k * FAST_CONFIG.inner_gap) for k in range(1, FAST_CONFIG.inner_folds + 1)]
        assert all(o < D(CUT) for o in origins)
        assert bundle.metrics["validation_rows"] > 0


# ---------- the offline evaluation ----------


class TestEvaluation:
    def test_folds_are_chronological_and_disjoint(self):
        v, t = evaluate.VALIDATION_ORIGINS, evaluate.TEST_ORIGINS
        assert v == sorted(v) and t == sorted(t)
        assert len(v) == 8 and len(t) == 5
        last_validation_end = v[-1] + timedelta(days=30)
        assert last_validation_end < t[0]  # validation windows end before testing starts
        assert t[-1] + timedelta(days=30) == date(2011, 12, 9)  # the last fold ends on the last data day

    def test_run_scores_each_fold_with_data_before_its_origin(self, state):
        plan = [("validation", date(2011, 1, 10)), ("test", date(2011, 2, 14))]
        report = evaluate.run_evaluation(state, FAST_CONFIG, origins=plan)
        assert [f["split"] for f in report["folds"]] == ["validation", "test"]
        fold = report["folds"][1]
        assert fold["origin"] == "2011-02-14" and fold["test_end"] == "2011-03-16"
        assert all(fold["origin"] < p["day"] <= fold["test_end"] for p in fold["series"])
        summary = report["summary"]["test"]["all"]["models"]
        assert set(summary) == set(evaluate.EVAL_MODELS)
        assert summary["stockwise"]["daily"]["wape"] is not None
        assert 0 <= report["summary"]["test"]["all"]["coverage_p10_p90"] <= 1

    def test_aggregate_combines_folds_exactly(self):
        def fold(actual, abs_error):
            s = {"n": 1, "actual": actual, "abs_error": abs_error, "error": 0.0}
            return {
                "daily": {"fast": {"moving_average": {b: s for b, _, _ in fc.BUCKETS}}},
                "totals": {"fast": {"moving_average": {str(h): s for h in evaluate.TOTAL_HORIZONS}}},
                "weekly": {"fast": {"moving_average": s}},
                "coverage": {"fast": {"inside": 1, "n": 2}},
                "selection": {"fast": "moving_average"},
            }
        agg = evaluate.aggregate([fold(10, 5), fold(30, 5)])
        assert agg["fast"]["models"]["moving_average"]["weekly"]["wape"] == pytest.approx(10 / 40)
        assert agg["all"]["coverage_p10_p90"] == 0.5
