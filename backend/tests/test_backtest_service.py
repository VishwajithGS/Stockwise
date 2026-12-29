"""Strategy backtesting in the app (Phase 6): job, tables, API, cache, no future data."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, insert, select

from app.models import (
    BacktestForecast,
    BacktestResult,
    BacktestRun,
    HistoricalSale,
    JobRun,
    JobStatus,
    Role,
    SimulationState,
    Supplier,
)
from app.services import backtest_service, calendar_service, forecast_service
from tests.conftest import at
from tests.forecast_helpers import FAST_CONFIG, synthetic_daily

TODAY = date(2010, 6, 30)
BODY = {
    "tuning_start": "2010-03-01", "tuning_end": "2010-04-30",
    "test_start": "2010-05-01", "test_end": "2010-05-31",
    "retrain_every_days": 28,
}


@pytest.fixture(autouse=True)
def fast_pipeline(monkeypatch):
    monkeypatch.setattr(forecast_service, "CONFIG", FAST_CONFIG)


def set_today(db, day: date) -> None:
    state = db.get(SimulationState, 1)
    if state is None:
        db.add(SimulationState(id=1, sim_date=day, start_date=day))
    else:
        state.sim_date = state.start_date = day
    db.commit()


@pytest.fixture
def shop(db, make_product):
    supplier = Supplier(name="Supplier T (synthetic)", avg_lead_time_days=4.0, lead_time_std_days=1.0, is_synthetic=True)
    db.add(supplier)
    db.commit()
    products = {k: make_product(sku=k.upper(), is_forecast_product=True, supplier_id=supplier.id,
                                unit_cost=Decimal("1.00"), unit_price=Decimal("2.50"))
                for k in ("fast", "slow")}
    other = make_product(sku="OTHER", supplier_id=supplier.id)
    daily, _ = synthetic_daily(date(2009, 12, 1), date(2010, 8, 31), {p.id: k for k, p in products.items()})
    db.execute(insert(HistoricalSale), [
        {"product_id": int(r.product_id), "invoice_no": f"S{i}", "sold_at": at(r.day.date(), 10),
         "quantity": int(r.units), "unit_price": Decimal("2.50")}
        for i, r in enumerate(daily.itertuples())
    ])
    db.add(HistoricalSale(product_id=other.id, invoice_no="X1", sold_at=at(date(2009, 12, 1)), quantity=1,
                          unit_price=Decimal("2.50")))
    calendar_service.rebuild_store_days(db)
    db.commit()
    set_today(db, TODAY)
    return {**products, "other": other}


@pytest.fixture
def manager(make_user):
    return make_user(Role.INVENTORY_MANAGER)


def start(client, headers, body=None):
    return client.post("/api/backtests", json=body or BODY, headers=headers)


@pytest.fixture
def finished(client, shop, manager, headers_for):
    r = start(client, headers_for(manager))
    assert r.status_code == 202, r.text
    return r.json()


def totals(db, run_id):
    return db.get(BacktestRun, run_id).summary


class TestRun:
    def test_job_runs_and_stores_results(self, client, db, shop, finished, manager, headers_for):
        run_id = finished["run"]["id"]
        job = db.get(JobRun, finished["job"]["id"])
        assert job.type == backtest_service.BACKTEST_JOB and job.status == JobStatus.SUCCEEDED, job.error
        assert job.progress == job.total and job.total > 0
        run = db.get(BacktestRun, run_id)
        assert run.job_id == job.id and run.finished_at is not None
        assert set(run.summary) == {"FIXED_THRESHOLD", "MA_ORDER_UP_TO", "ML_ORDER_UP_TO"}
        assert run.summary_text and "lowest total inventory cost" in run.summary_text
        assert run.tuning["ML_ORDER_UP_TO"]["chosen"]["service_level"] in backtest_service.bt.SERVICE_LEVEL_GRID
        n = db.scalar(select(func.count()).select_from(BacktestResult).where(BacktestResult.run_id == run_id))
        assert n == 3 * 2  # strategies x forecast products

        h = headers_for(manager)
        detail = client.get(f"/api/backtests/{run_id}", headers=h).json()
        assert detail["status"] == "SUCCEEDED" and detail["best_strategy"] in detail["summary"]
        assert detail["assumptions"] and "proxy" in detail["demand_note"]
        table = client.get(f"/api/backtests/{run_id}/products", headers=h).json()
        assert len(table["items"]) == 2
        savings = [r["ml_saving_vs_ma"] for r in table["items"]]
        assert savings == sorted(savings, reverse=True)
        pid = shop["fast"].id
        series = client.get(f"/api/backtests/{run_id}/products/{pid}/series", headers=h).json()
        assert len(series["days"]) == 31
        for s in series["strategies"].values():
            assert len(s["stock"]) == len(s["lost"]) == len(s["ordered"]) == 31
            assert min(s["stock"]) >= 0
        assert client.get(f"/api/backtests/{run_id}/products/{shop['other'].id}/series", headers=h).status_code == 404

    def test_every_strategy_saw_the_same_demand(self, db, finished):
        rows = db.scalars(select(BacktestResult).where(BacktestResult.run_id == finished["run"]["id"])).all()
        by_product = {}
        for r in rows:
            by_product.setdefault(r.product_id, set()).add(r.units_demanded)
        assert all(len(v) == 1 for v in by_product.values())

    def test_forecasts_are_cached_and_reused(self, client, db, finished, manager, headers_for):
        first = db.get(BacktestRun, finished["run"]["id"]).details["forecasts"]
        assert first["computed"] == first["forecast_days"] > 0 and first["fits"] > 0
        r = start(client, headers_for(manager), {**BODY, "ordering_cost": "5.00"})
        assert r.status_code == 202, r.text
        again = db.get(BacktestRun, r.json()["run"]["id"])
        assert again.details["forecasts"]["cached"] == first["forecast_days"]
        assert again.details["forecasts"]["computed"] == 0
        # Same forecasts, cheaper orders: ML results differ only through the costs.
        assert again.summary["ML_ORDER_UP_TO"]["totals"]["ordering_cost"] <= totals(db, finished["run"]["id"])["ML_ORDER_UP_TO"]["totals"]["ordering_cost"]
        assert db.scalar(select(func.count()).select_from(BacktestForecast)) == first["forecast_days"]

    def test_demand_after_the_test_period_changes_nothing(self, client, db, shop, finished, manager, headers_for):
        """Future rows (scaled x100) after the test period: different data fingerprint, so
        every forecast is recomputed, and every result is the same."""
        before = totals(db, finished["run"]["id"])
        db.execute(insert(HistoricalSale), [
            {"product_id": shop["fast"].id, "invoice_no": f"F{i}", "sold_at": at(date(2010, 6, 1) + timedelta(days=i), 9),
             "quantity": 5000, "unit_price": Decimal("2.50")}
            for i in range(25)
        ])
        db.commit()
        r = start(client, headers_for(manager))
        assert r.status_code == 202, r.text
        after = db.get(BacktestRun, r.json()["run"]["id"])
        assert after.details["forecasts"]["computed"] == after.details["forecasts"]["forecast_days"]
        assert after.summary == before


class TestRules:
    def test_roles(self, client, shop, make_user, headers_for):
        staff = headers_for(make_user(Role.SALES_STAFF))
        assert client.get("/api/backtests", headers=staff).status_code == 403
        assert client.get("/api/backtests/defaults", headers=staff).status_code == 403
        assert start(client, staff).status_code == 403
        assert client.get("/api/backtests").status_code == 401
        owner = headers_for(make_user(Role.OWNER))
        assert client.get("/api/backtests/defaults", headers=owner).status_code == 200

    def test_defaults(self, client, shop, manager, headers_for):
        d = client.get("/api/backtests/defaults", headers=headers_for(manager)).json()
        assert d["available"] and d["latest_end"] == TODAY.isoformat() and d["earliest_start"] == "2010-03-01"
        p = d["periods"]
        assert p["tuning_start"] == "2010-03-01" and p["test_end"] == TODAY.isoformat()
        assert {x["sku"] for x in d["products"]} == {"FAST", "SLOW"}
        assert d["ordering_cost"] == "20.00" and d["ordering_cost_is_synthetic"]

    @pytest.mark.parametrize("change, message", [
        ({"test_end": "2010-07-01"}, "must end by"),
        ({"tuning_start": "2010-02-01"}, "at the earliest"),
        ({"tuning_end": "2010-03-20"}, "at least 56 days"),
        ({"test_start": "2010-04-30"}, "after the tuning period"),
        ({"test_end": "2010-05-20"}, "at least 28 days"),
    ])
    def test_invalid_periods(self, client, shop, manager, headers_for, change, message):
        r = start(client, headers_for(manager), {**BODY, **change})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_backtest_period"
        assert message in r.json()["error"]["message"]

    def test_only_forecast_products(self, client, shop, manager, headers_for):
        r = start(client, headers_for(manager), {**BODY, "product_ids": [shop["other"].id]})
        assert r.status_code == 400 and r.json()["error"]["code"] == "not_forecast_products"
        assert start(client, headers_for(manager), {**BODY, "retrain_every_days": 14}).status_code == 422

    def test_one_backtest_at_a_time(self, client, db, shop, manager, headers_for):
        db.add(JobRun(type=backtest_service.BACKTEST_JOB, status=JobStatus.RUNNING, params={}))
        db.commit()
        r = start(client, headers_for(manager))
        assert r.status_code == 409 and r.json()["error"]["code"] == "backtest_running"

    def test_subset_of_products(self, client, db, shop, manager, headers_for):
        r = start(client, headers_for(manager), {**BODY, "product_ids": [shop["slow"].id]})
        assert r.status_code == 202, r.text
        run = db.get(BacktestRun, r.json()["run"]["id"])
        assert run.product_count == 1 and not run.config["all_forecast_products"]


class TestVisibility:
    def test_runs_ending_after_today_are_hidden(self, client, db, finished, manager, headers_for):
        h = headers_for(manager)
        run_id = finished["run"]["id"]
        assert [r["id"] for r in client.get("/api/backtests", headers=h).json()["items"]] == [run_id]
        set_today(db, date(2010, 5, 15))  # e.g. after a reset to an earlier start
        listing = client.get("/api/backtests", headers=h).json()
        assert listing["items"] == [] and listing["hidden_future_runs"] == 1
        for path in ("", "/products", f"/products/{db.scalars(select(BacktestResult.product_id)).first()}/series"):
            assert client.get(f"/api/backtests/{run_id}{path}", headers=h).status_code == 404
        set_today(db, TODAY)
        assert client.get(f"/api/backtests/{run_id}", headers=h).status_code == 200

    def test_a_job_started_after_a_reset_fails_cleanly(self, db, shop, manager):
        run = BacktestRun(created_by=manager.id, tuning_start=date(2010, 3, 1), tuning_end=date(2010, 4, 30),
                          test_start=date(2010, 5, 1), test_end=date(2010, 5, 31), product_count=2, config={}, details={})
        db.add(run)
        db.commit()
        set_today(db, date(2010, 5, 10))
        with pytest.raises(Exception) as e:
            backtest_service.run(db, None, run.id)
        assert "after simulated today" in str(e.value)

    def test_settings_show_the_ordering_cost(self, client, shop, make_user, headers_for):
        s = client.get("/api/settings", headers=headers_for(make_user(Role.OWNER))).json()
        assert s["ordering_cost"] == "20.00" and s["ordering_cost_is_synthetic"] is True
