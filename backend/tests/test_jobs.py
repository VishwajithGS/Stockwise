"""Background jobs: lifecycle, failures, startup recovery, the clock lock and roles."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.jobs.registry import JobContext, register_job_type
from app.models import JobRun, JobStatus, Role, SimulationState
from app.services import clock_service, job_service, simulation_service
from tests.conftest import START


@register_job_type("test.echo")
def _echo(ctx: JobContext) -> dict:
    ctx.progress(1, 2, "half way")
    return {"echo": ctx.params["value"]}


@register_job_type("test.boom")
def _boom(ctx: JobContext) -> dict:
    raise RuntimeError("something broke")


@register_job_type("test.locked", uses_clock_lock=True)
def _locked(ctx: JobContext) -> dict:
    state = ctx.db.get(SimulationState, 1)
    return {"lock_held": state.is_running}


@pytest.fixture
def started(db, make_product, add_history, history_span):
    p = make_product()
    add_history(p, START - timedelta(days=5), 90)
    for n in range(1, 40):
        add_history(p, START + timedelta(days=n), 1)
    simulation_service.set_start_date(db, START)
    return p


def test_successful_job_records_result_and_progress(db, make_user):
    job = job_service.enqueue(db, "test.echo", {"value": 42}, make_user(Role.OWNER))
    assert job.status == JobStatus.SUCCEEDED
    assert job.result == {"echo": 42}
    assert (job.progress, job.total, job.message) == (2, 2, "half way")
    assert job.started_at and job.finished_at


def test_failed_job_records_the_error(db):
    job = job_service.enqueue(db, "test.boom", {}, None)
    assert job.status == JobStatus.FAILED
    assert "something broke" in job.error


def test_clock_job_holds_the_lock_while_running_and_releases_it(db):
    job = job_service.enqueue(db, "test.locked", {}, None)
    assert job.result == {"lock_held": True}
    db.expire_all()
    assert db.get(SimulationState, 1).is_running is False


def test_clock_job_refused_while_the_clock_is_busy(db):
    clock_service.ensure_state(db)
    clock_service.try_claim_lock(db)
    db.commit()
    with pytest.raises(Exception) as exc:
        job_service.enqueue(db, "test.locked", {}, None)
    assert getattr(exc.value, "code", None) == "clock_busy"
    assert db.scalar(select(JobRun).where(JobRun.type == "test.locked")) is None


def test_unknown_job_type_rejected(db):
    with pytest.raises(Exception) as exc:
        job_service.enqueue(db, "nope", {}, None)
    assert exc.value.code == "unknown_job_type"


def test_startup_recovery_fails_interrupted_jobs_and_frees_the_clock(db):
    db.add(SimulationState(id=1, sim_date=START, start_date=START, is_running=True))
    db.add_all([JobRun(type="simulation.advance", status=JobStatus.RUNNING, params={}),
                JobRun(type="simulation.advance", status=JobStatus.PENDING, params={}),
                JobRun(type="simulation.advance", status=JobStatus.SUCCEEDED, params={})])
    db.commit()

    assert job_service.recover_interrupted(db) == 2
    db.expire_all()
    statuses = [j.status for j in db.scalars(select(JobRun).order_by(JobRun.id))]
    assert statuses == [JobStatus.FAILED, JobStatus.FAILED, JobStatus.SUCCEEDED]
    assert db.get(SimulationState, 1).is_running is False


class TestClockApi:
    def test_advance_runs_as_a_job_and_moves_the_clock(self, client, make_user, headers_for, started):
        h = headers_for(make_user(Role.INVENTORY_MANAGER))
        r = client.post("/api/simulation/advance", json={"days": 7}, headers=h)
        assert r.status_code == 202
        job = r.json()
        assert job["type"] == "simulation.advance"
        assert job["status"] == "SUCCEEDED"  # jobs run inline in tests
        assert job["result"]["advanced_days"] == 7

        polled = client.get(f"/api/jobs/{job['id']}", headers=h).json()
        assert polled["percent"] == 100 and polled["is_finished"] is True

        clock = client.get("/api/simulation/clock", headers=h).json()
        assert clock["today"] == (START + timedelta(days=7)).isoformat()
        assert clock["is_running"] is False and clock["active_job"] is None
        assert clock["last_job"]["id"] == job["id"]

    def test_concurrent_advance_returns_409(self, client, db, make_user, headers_for, started):
        state = db.get(SimulationState, 1)
        state.is_running = True  # another advance is in progress
        db.commit()
        r = client.post(
            "/api/simulation/advance", json={"days": 1}, headers=headers_for(make_user(Role.OWNER))
        )
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "clock_busy"

    @pytest.mark.parametrize("days", [0, 2, 31, -1])
    def test_only_1_7_or_30_days(self, client, make_user, headers_for, started, days):
        r = client.post("/api/simulation/advance", json={"days": days}, headers=headers_for(make_user(Role.OWNER)))
        assert r.status_code == 422

    @pytest.mark.parametrize(
        "role,expected", [(Role.OWNER, 202), (Role.INVENTORY_MANAGER, 202), (Role.SALES_STAFF, 403)]
    )
    def test_advance_roles(self, client, make_user, headers_for, started, role, expected):
        r = client.post("/api/simulation/advance", json={"days": 1}, headers=headers_for(make_user(role)))
        assert r.status_code == expected

    @pytest.mark.parametrize(
        "role,expected", [(Role.OWNER, 202), (Role.INVENTORY_MANAGER, 403), (Role.SALES_STAFF, 403)]
    )
    def test_start_date_roles(self, client, make_user, headers_for, started, role, expected):
        r = client.post(
            "/api/simulation/start-date",
            json={"start_date": "2011-03-07", "confirm": True},
            headers=headers_for(make_user(role)),
        )
        assert r.status_code == expected

    def test_start_date_job_resets_the_timeline(self, client, make_user, headers_for, started):
        h = headers_for(make_user(Role.OWNER))
        r = client.post("/api/simulation/start-date", json={"start_date": "2011-03-07", "confirm": True}, headers=h)
        assert r.json()["status"] == "SUCCEEDED"
        assert r.json()["result"]["start_date"] == "2011-03-07"
        clock = client.get("/api/simulation/clock", headers=h).json()
        assert (clock["today"], clock["start_date"]) == ("2011-03-07", "2011-03-07")

    def test_start_date_requires_confirmation_and_valid_date(self, client, make_user, headers_for, started):
        h = headers_for(make_user(Role.OWNER))
        r = client.post("/api/simulation/start-date", json={"start_date": "2011-03-07", "confirm": False}, headers=h)
        assert r.json()["error"]["code"] == "confirmation_required"
        r = client.post("/api/simulation/start-date", json={"start_date": "2009-12-05", "confirm": True}, headers=h)
        assert r.json()["error"]["code"] == "start_date_out_of_range"

    def test_jobs_list_for_managers_only(self, client, make_user, headers_for, started):
        assert client.get("/api/jobs", headers=headers_for(make_user(Role.SALES_STAFF))).status_code == 403
        jobs = client.get("/api/jobs", headers=headers_for(make_user(Role.OWNER))).json()
        assert isinstance(jobs, list)
