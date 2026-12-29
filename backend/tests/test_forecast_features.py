"""Forecasting calendar and features: closed days, lags on open days, and no leakage."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.data.config import DAILY_PARQUET
from app.ml import calendar, features
from app.ml.features import FEATURES, add_state_features, build_panel, sba_path
from app.ml.forecast import ForecastConfig, training_rows
from tests.forecast_helpers import synthetic_daily

D = pd.Timestamp


# ---------- the planning calendar ----------


class TestCalendar:
    @pytest.mark.parametrize(
        "day",
        [
            date(2011, 3, 12),  # Saturday
            date(2011, 4, 22),  # Good Friday
            date(2011, 4, 24),  # Easter Sunday
            date(2011, 4, 25),  # Easter Monday
            date(2011, 4, 29),  # royal wedding bank holiday
            date(2010, 12, 27),  # Christmas Day (substitute)
            date(2010, 12, 24),
            date(2010, 12, 30),
            date(2011, 1, 2),  # Sunday inside the closure
            date(2011, 1, 3),
        ],
    )
    def test_closed(self, day):
        assert calendar.planned_closed(day)

    @pytest.mark.parametrize("day", [date(2011, 3, 13), date(2011, 3, 15), date(2011, 1, 4), date(2010, 12, 23)])
    def test_open(self, day):
        assert not calendar.planned_closed(day)

    def test_christmas_helpers(self):
        assert calendar.days_until_christmas(date(2011, 12, 20)) == 5
        assert calendar.days_until_christmas(date(2011, 12, 26)) == 365
        assert calendar.is_pre_christmas(date(2011, 9, 1))
        assert calendar.is_pre_christmas(date(2011, 12, 23))
        assert not calendar.is_pre_christmas(date(2011, 12, 24))
        assert not calendar.is_pre_christmas(date(2011, 8, 31))

    def test_rule_reproduces_the_dataset_calendar(self):
        """Every closed day in the dataset is planned closed; the only planned-closed
        day the shop opened on is Saturday 2009-12-05."""
        if not DAILY_PARQUET.exists():
            pytest.skip("processed dataset not available")
        d = pd.read_parquet(DAILY_PARQUET, columns=["date", "store_open"]).drop_duplicates("date").rename(columns={"date": "day"})
        actual_closed = {pd.Timestamp(x).date() for x in d.loc[~d["store_open"], "day"]}
        days = pd.date_range(d["day"].min(), d["day"].max())
        planned = {x.date() for x in days if calendar.planned_closed(x.date())}
        assert actual_closed <= planned
        assert planned - actual_closed == {date(2009, 12, 5)}


# ---------- panel and state features ----------


def tiny():
    # Mon 2011-03-07 .. Mon 2011-03-14; Saturday the 12th is closed.
    daily = pd.DataFrame(
        {
            "product_id": [1, 1, 1, 1, 1, 2],
            "day": [D("2011-03-07"), D("2011-03-08"), D("2011-03-10"), D("2011-03-13"), D("2011-03-15"), D("2011-03-09")],
            "units": [4.0, 6.0, 2.0, 8.0, 99.0, 5.0],
            "revenue": [8.0, 12.0, 4.0, 16.0, 198.0, 15.0],
        }
    )
    return daily, [date(2011, 3, 12)]


class TestPanel:
    def test_open_days_only_zero_filled_from_first_sale_and_cut_at_cutoff(self):
        daily, closed = tiny()
        p = build_panel(daily, closed, date(2011, 3, 14))
        p1 = p[p["product_id"] == 1]
        assert list(p1["day"].dt.day) == [7, 8, 9, 10, 11, 13, 14]  # no 12th (closed), no 15th (after cutoff)
        assert list(p1["units"]) == [4, 6, 0, 2, 0, 8, 0]
        assert p[p["product_id"] == 2]["day"].min() == D("2011-03-09")  # starts at its first sale

    def test_lags_count_open_days(self):
        daily, closed = tiny()
        s = add_state_features(build_panel(daily, closed, date(2011, 3, 14)))
        last = s[s["product_id"] == 1].iloc[-1]  # Monday the 14th
        assert last["lag_1"] == 0  # the 14th itself
        assert last["lag_7"] == 4  # 7th most recent open day: the 7th (the closed 12th is skipped)
        assert last["mean_7"] == pytest.approx((4 + 6 + 0 + 2 + 0 + 8 + 0) / 7)
        assert last["days_since_sale"] == 1  # last sale on the 13th, one open day earlier
        assert last["price_28"] == pytest.approx(2.0)
        assert last["sw_0"] == pytest.approx((4 + 0) / 2)  # Mondays: the 7th and the 14th

    def test_sba_path(self):
        out = sba_path(np.array([0, 0, 6, 0, 3]), alpha=0.5)
        assert out[0] == out[1] == 0  # nothing known yet
        assert out[2] == pytest.approx(0.75 * 6 / 3)  # first demand after 3 periods
        assert out[3] == out[2]  # no demand: unchanged
        size, interval = 6 + 0.5 * (3 - 6), 3 + 0.5 * (2 - 3)
        assert out[4] == pytest.approx(0.75 * size / interval)


class TestNoLeakage:
    CUT = date(2010, 11, 30)

    @pytest.fixture
    def data(self):
        return synthetic_daily(date(2010, 3, 1), date(2011, 2, 28), {1: "fast", 2: "slow", 3: "intermittent"})

    def test_features_up_to_the_cutoff_ignore_later_rows(self, data):
        daily, closed = data
        full = add_state_features(build_panel(daily, closed, date(2011, 2, 28)))
        cut = add_state_features(build_panel(daily, [c for c in closed if c <= self.CUT], self.CUT))
        head = full[full["day"] <= D(self.CUT)].reset_index(drop=True)
        pd.testing.assert_frame_equal(head, cut.reset_index(drop=True), check_dtype=False)

    def test_changing_the_future_changes_nothing_before_it(self, data):
        daily, closed = data
        base = add_state_features(build_panel(daily, closed, date(2011, 2, 28)))
        shocked = daily.copy()
        later = shocked["day"] > D(self.CUT)
        shocked.loc[later, "units"] *= 1000
        shocked.loc[later, "revenue"] *= 7
        other = add_state_features(build_panel(shocked, closed, date(2011, 2, 28)))
        before = base["day"] <= D(self.CUT)
        pd.testing.assert_frame_equal(base[before], other[before])

    def test_training_rows_never_target_after_the_cutoff(self, data):
        daily, closed = data
        state = add_state_features(build_panel(daily, closed, date(2011, 2, 28)))
        rows = training_rows(state, self.CUT, ForecastConfig(min_history=28))
        assert not rows.empty
        assert rows["target_day"].max() <= D(self.CUT)
        assert rows["day"].max() < D(self.CUT)
        assert (rows["target_day"] > rows["day"]).all()
        # Only days the shop traded are targets.
        assert not rows["target_day"].map(lambda d: calendar.planned_closed(d.date())).any()

    def test_model_matrix_has_every_feature(self, data):
        daily, closed = data
        state = add_state_features(build_panel(daily, closed, date(2011, 2, 28)))
        rows = training_rows(state, self.CUT, ForecastConfig(min_history=28))
        X = features.model_matrix(rows.head(50))
        assert list(X.columns) == FEATURES
        assert X["h"].between(1, 30).all()
