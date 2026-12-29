"""Forecasting in the app: jobs chained onto the clock, weekly retraining, no use of
demand after simulated today, the reset, and the API."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import func, insert, select, text, update

from app.core.config import settings
from app.jobs.registry import register_job_type
from app.models import (
    Forecast,
    ForecastExplanation,
    HistoricalSale,
    JobRun,
    JobStatus,
    ModelRun,
    ModelRunKind,
    ProductForecastStat,
    Role,
    SimulationState,
)
from app.services import calendar_service, clock_service, forecast_service, job_service, simulation_service
from tests.conftest import START, at
from tests.forecast_helpers import FAST_CONFIG, synthetic_daily

KINDS = {"fast": "fast", "slow": "slow", "intermittent": "intermittent"}


@pytest.fixture(autouse=True)
def fast_pipeline(monkeypatch):
    monkeypatch.setattr(forecast_service, "CONFIG", FAST_CONFIG)


@pytest.fixture
def shop(db, make_product, history_span):
    """Three forecast products with demand from June 2010 to June 2011, and the calendar."""
    products = {k: make_product(sku=k.upper(), is_forecast_product=True) for k in KINDS}
    daily, _ = synthetic_daily(date(2010, 6, 1), date(2011, 6, 30), {p.id: KINDS[k] for k, p in products.items()})
    db.execute(
        insert(HistoricalSale),
        [
            {"product_id": int(r.product_id), "invoice_no": f"S{i}", "sold_at": at(r.day.date(), 10),
             "quantity": int(r.units), "unit_price": Decimal("2.00")}
            for i, r in enumerate(daily.itertuples())
        ],
    )
    calendar_service.rebuild_store_days(db)
    db.commit()
    return products


@pytest.fixture
def owner(make_user):
    return make_user(Role.OWNER)


@pytest.fixture
def started(client, shop, owner, headers_for):
    r = client.post("/api/simulation/start-date", json={"start_date": START.isoformat(), "confirm": True},
                    headers=headers_for(owner))
    assert r.status_code == 202, r.text
    return r.json()


def advance(client, headers, days):
    r = client.post("/api/simulation/advance", json={"days": days}, headers=headers)
    assert r.status_code == 202, r.text
    return r.json()


def clock(client, headers):
    return client.get("/api/simulation/clock", headers=headers).json()


# ---------- chaining and retraining ----------


class TestJobs:
    def test_new_timeline_trains_and_forecasts(self, client, db, owner, headers_for, started, shop):
        c = clock(client, headers_for(owner))
        assert c["is_running"] is False
        assert c["last_job"]["type"] == "simulation.set_start_date"
        follow = c["followup_job"]
        assert follow["type"] == forecast_service.GENERATE_JOB and follow["status"] == "SUCCEEDED", follow
        assert follow["parent_job_id"] == c["last_job"]["id"]
        assert follow["result"]["trained"] is True and follow["result"]["forecast_date"] == START.isoformat()

        run = db.scalar(select(ModelRun))
        assert run.kind == ModelRunKind.TRAINING and run.trained_until == START
        assert run.timeline_id == db.get(SimulationState, 1).timeline_id
        assert Path(run.artifact_path).exists() and Path(run.artifact_path).is_relative_to(settings.ARTIFACTS_DIR)
        rows = db.scalars(select(Forecast)).all()
        assert len(rows) == 3 * 30
        assert {r.forecast_date for r in rows} == {START}
        assert all(r.target_date > START for r in rows)
        assert db.scalar(select(func.count()).select_from(ProductForecastStat)) == 3
        expl = db.scalars(select(ForecastExplanation)).all()
        assert {(e.product_id, e.horizon) for e in expl} == {(p.id, h) for p in shop.values() for h in (7, 14, 30)}

    def test_advance_regenerates_and_retrains_weekly(self, client, db, owner, headers_for, started):
        h = headers_for(owner)
        advance(client, h, 1)
        follow = clock(client, h)["followup_job"]
        assert follow["status"] == "SUCCEEDED" and follow["result"]["trained"] is False
        assert follow["result"]["forecast_date"] == (START + timedelta(days=1)).isoformat()
        advance(client, h, 7)
        follow = clock(client, h)["followup_job"]
        assert follow["result"]["trained"] is True  # the model was 8 days old
        assert db.scalar(select(func.count()).select_from(ModelRun)) == 2
        dates = set(db.scalars(select(Forecast.forecast_date).distinct()))
        assert dates == {START, START + timedelta(days=1), START + timedelta(days=8)}

    def test_chaining_can_be_turned_off(self, client, db, owner, headers_for, started, monkeypatch):
        monkeypatch.setattr(settings, "FORECAST_AFTER_CLOCK_JOBS", False)
        advance(client, headers_for(owner), 1)
        assert clock(client, headers_for(owner))["followup_job"] is None

    def test_retrain_endpoint_and_busy_clock(self, client, db, make_user, headers_for, started):
        manager = headers_for(make_user(Role.INVENTORY_MANAGER))
        r = client.post("/api/forecasts/train", headers=manager)
        assert r.status_code == 202 and r.json()["type"] == forecast_service.TRAIN_JOB
        assert client.get(f"/api/jobs/{r.json()['id']}", headers=manager).json()["status"] == "SUCCEEDED"
        db.execute(update(SimulationState).values(is_running=True))
        db.commit()
        r = client.post("/api/forecasts/train", headers=manager)
        assert r.status_code == 409 and r.json()["error"]["code"] == "clock_busy"


# Job types for the lock-handover tests (names unique to this file; registered once).
_SEEN: dict = {}


@register_job_type("forecast_test.parent", uses_clock_lock=True)
def _parent(ctx):
    ctx.chain("forecast_test.child", {"x": 1})
    return {"ok": True}


@register_job_type("forecast_test.child", uses_clock_lock=True)
def _child(ctx):
    _SEEN["running"] = clock_service.get_state(ctx.db).is_running
    _SEEN["params"] = ctx.params
    return None


@register_job_type("forecast_test.parent_of_failure", uses_clock_lock=True)
def _parent_of_failure(ctx):
    ctx.chain("forecast_test.failing_child")
    return None


@register_job_type("forecast_test.failing_child", uses_clock_lock=True)
def _failing_child(ctx):
    raise RuntimeError("boom")


class TestLockHandover:
    def test_follow_up_job_holds_the_clock_and_releases_it(self, db):
        _SEEN.clear()
        job = job_service.enqueue(db, "forecast_test.parent", {}, None)
        assert job.status == JobStatus.SUCCEEDED
        kid = db.scalar(select(JobRun).where(JobRun.parent_job_id == job.id))
        assert kid.type == "forecast_test.child" and kid.status == JobStatus.SUCCEEDED
        assert _SEEN == {"running": True, "params": {"x": 1}}  # the lock was never released in between
        db.expire_all()
        assert clock_service.get_state(db).is_running is False

    def test_failed_follow_up_releases_the_clock(self, db):
        job = job_service.enqueue(db, "forecast_test.parent_of_failure", {}, None)
        kid = db.scalar(select(JobRun).where(JobRun.parent_job_id == job.id))
        assert job.status == JobStatus.SUCCEEDED and kid.status == JobStatus.FAILED
        db.expire_all()
        assert clock_service.get_state(db).is_running is False


# ---------- no demand after today ----------


def test_forecasts_ignore_demand_after_today(db, started):
    today = clock_service.get_today(db)

    def p50s():
        return np.array(db.scalars(
            select(Forecast.p50).where(Forecast.forecast_date == today)
            .order_by(Forecast.product_id, Forecast.target_date)
        ).all())

    forecast_service.generate(db, None, force_train=True)
    before = p50s()
    db.execute(
        update(HistoricalSale)
        .where(HistoricalSale.sold_at >= clock_service.day_start(today + timedelta(days=1)))
        .values(quantity=HistoricalSale.quantity * 100 + 500)
    )
    db.commit()
    forecast_service.generate(db, None, force_train=True)
    np.testing.assert_allclose(p50s(), before)


def test_new_timeline_deletes_models_and_forecasts_but_keeps_evaluations(db, started):
    db.add(ModelRun(kind=ModelRunKind.EVALUATION, model_type="x", trained_until=date(2011, 12, 9), metrics={}))
    db.commit()
    simulation_service.set_start_date(db, date(2011, 2, 1))
    assert db.scalar(select(func.count()).select_from(Forecast)) == 0
    assert db.scalar(select(func.count()).select_from(ForecastExplanation)) == 0
    kinds = db.scalars(select(ModelRun.kind)).all()
    assert kinds == [ModelRunKind.EVALUATION]


# ---------- the API ----------


class TestApi:
    def test_roles(self, client, make_user, headers_for, started, shop):
        staff = headers_for(make_user(Role.SALES_STAFF))
        for path in ("", "/performance", "/accuracy", "/evaluation", f"/{shop['fast'].id}"):
            assert client.get(f"/api/forecasts{path}", headers=staff).status_code == 403
        assert client.post("/api/forecasts/train", headers=staff).status_code == 403

    def test_overview_product_and_explanation(self, client, make_user, headers_for, started, shop, history_span):
        h = headers_for(make_user(Role.INVENTORY_MANAGER))
        ov = client.get("/api/forecasts", headers=h).json()
        assert ov["forecast_date"] == START.isoformat() and len(ov["items"]) == 3
        assert {i["group"] for i in ov["items"]} <= {"fast", "slow", "intermittent", "new"}
        assert all(i["next_7_p50"] is not None and i["daily_error_std"] >= 0 for i in ov["items"])
        assert "proxy for demand" in ov["demand_note"]

        pid = shop["fast"].id
        f = client.get(f"/api/forecasts/{pid}", params={"horizon": 7}, headers=h).json()
        assert len(f["forecast"]) == 7
        assert f["history"][-1]["day"] == START.isoformat()  # never past today
        assert all(p["p10"] <= p["p50"] <= p["p90"] for p in f["forecast"])
        assert all(p["p50"] == 0 for p in f["forecast"] if p["is_closed"])
        assert len(client.get(f"/api/forecasts/{pid}", headers=h).json()["forecast"]) == 30

        e = client.get(f"/api/forecasts/{pid}/explanation", params={"horizon": 14}, headers=h).json()
        assert e["available"] is True and e["explanation"]["summary"]
        if e["model_name"] == "lightgbm":
            assert e["explanation"]["drivers"] and all(d["text"] for d in e["explanation"]["drivers"])

        assert client.get(f"/api/forecasts/{history_span.id}", headers=h).status_code == 404  # not a forecast product
        r = client.get(f"/api/forecasts/{pid}", params={"horizon": 10}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_horizon"

    def test_performance(self, client, make_user, headers_for, started):
        h = headers_for(make_user(Role.OWNER))
        p = client.get("/api/forecasts/performance", headers=h).json()
        assert p["trained_until"] == START.isoformat()
        assert set(p["groups"]) == {"fast", "slow", "intermittent", "new"}
        assert p["groups"]["new"]["selected"] == "moving_average"
        assert "moving_average" in p["overall_validation"]

    def test_accuracy_uses_only_days_up_to_today(self, client, db, owner, headers_for, started):
        h = headers_for(owner)
        advance(client, h, 7)
        a = client.get("/api/forecasts/accuracy", params={"lead": "1-7"}, headers=h).json()
        today = clock_service.get_today(db)
        assert a["days"] > 0 and a["overall"]["n"] > 0
        assert all(date.fromisoformat(p["day"]) <= today for p in a["series"])
        assert client.get("/api/forecasts/accuracy", params={"lead": "x"}, headers=h).status_code == 422

    def test_evaluation_shows_only_folds_that_ended(self, client, db, owner, headers_for, started):
        sums = {"n": 1, "actual": 10.0, "abs_error": 5.0, "error": -1.0}
        def fold(name, end):
            return {
                "name": name, "split": "test", "origin": "2010-12-01", "test_end": end, "objective": "l1",
                "selection": {"fast": "lightgbm"}, "groups": {"fast": 1}, "products_forecast": 1, "series": [],
                "daily": {"fast": {"lightgbm": {b: sums for b in ("1-7", "8-14", "15-30")}}},
                "totals": {"fast": {"lightgbm": {"7": sums, "14": sums, "30": sums}}},
                "weekly": {"fast": {"lightgbm": sums}},
                "coverage": {"fast": {"inside": 1, "n": 1}},
            }
        report = {"folds": [fold("test-1", "2010-12-31"), fold("test-2", "2011-08-01")], "notes": ["n"]}
        db.add(ModelRun(kind=ModelRunKind.EVALUATION, model_type="rolling_origin_evaluation",
                        trained_until=date(2011, 12, 9), metrics=report))
        db.commit()
        ev = client.get("/api/forecasts/evaluation", headers=headers_for(owner)).json()
        assert ev["folds_total"] == 2 and ev["folds_visible"] == 1
        assert [f["name"] for f in ev["folds"]] == ["test-1"]
        assert ev["summary"]["test"]["fast"]["models"]["lightgbm"]["daily"]["wape"] == 0.5
