"""Live mode: the clock modes, the business context, the one-way switch and the
full reset, live day boundaries, the demand source, the nightly refresh and the
live forecast-product selection.

Wall-clock time is frozen by replacing clock_service.wall_now (the only place that
reads it for business time).
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.core import business
from app.core.config import settings
from app.core.errors import ConflictError
from app.ml import calendar, forecast_data
from app.models import HistoricalSale, Product, Role, User
from app.models.analytics import DailyStock, StoreDay
from app.models.app_settings import AppSettings
from app.models.enums import ClockMode, JobStatus, MovementReason, SaleSource
from app.models.job_run import JobRun
from app.models.sale import Sale
from app.models.simulation_state import SimulationState
from app.models.stock_movement import StockMovement
from app.schemas.workspace import BusinessSettings
from app.services import (
    business_service,
    calendar_service,
    clock_service,
    forecast_service,
    live_service,
    simulation_service,
    workspace_service,
)
from app.simulation import db_runner
from tests.conftest import START, at

IST = ZoneInfo("Asia/Kolkata")
# 20:00 UTC on 10 March is 01:30 on 11 March in India: the business day is the 11th.
FIXED = datetime(2026, 3, 10, 20, 0, tzinfo=timezone.utc)
TODAY = date(2026, 3, 11)


@pytest.fixture
def frozen(monkeypatch):
    now = {"t": FIXED}
    monkeypatch.setattr(clock_service, "wall_now", lambda zone: now["t"].astimezone(zone))
    return now


@pytest.fixture
def owner(make_user) -> User:
    return make_user(Role.OWNER, email="boss@shop.example")


@pytest.fixture
def sim_clock(db):
    db.add(SimulationState(id=1, sim_date=START, start_date=START))
    db.commit()


@pytest.fixture
def live(db, owner, frozen, sim_clock):
    """Live setup done (closed on Sundays), context loaded in this thread."""
    workspace_service.start_live_setup(db, owner, "LIVE", BusinessSettings(closed_weekdays=[6]))
    return db


def local(d: date, hour: int, minute: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=IST)


def add_sale(db, product, when: datetime, qty: int = 1, invoice: str | None = None,
             source: SaleSource = SaleSource.IMPORTED):
    db.add(Sale(product_id=product.id, quantity=qty, unit_price=Decimal("10.00"),
                invoice_no=invoice or f"INV-{when.isoformat()}-{product.id}", sold_at=when, source=source))
    db.commit()


# ---------- today, day boundaries, the business context ----------


def test_get_today_in_simulation_is_the_simulated_date(db, sim_clock, frozen):
    assert clock_service.get_today(db) == START
    assert clock_service.day_start(START) == datetime(2011, 1, 3, tzinfo=timezone.utc)


def test_get_today_in_live_mode_is_the_real_date_in_the_business_time_zone(live):
    assert clock_service.get_today(live) == TODAY  # not 10 March, the UTC date
    assert clock_service.day_start(TODAY) == datetime(2026, 3, 10, 18, 30, tzinfo=timezone.utc)
    assert clock_service.get_now(live).astimezone(timezone.utc) == FIXED
    assert business.current().currency == "INR"


def test_live_mode_without_a_loaded_context_fails_loudly(live):
    business.set_context(business.SIMULATION_CONTEXT)
    with pytest.raises(RuntimeError, match="business context"):
        clock_service.get_today(live)


def test_clock_endpoint_reports_the_mode(client, live, owner, headers_for):
    body = client.get("/api/simulation/clock", headers=headers_for(owner)).json()
    assert body["mode"] == "LIVE" and body["setup_complete"] is False
    assert body["today"] == TODAY.isoformat() and body["live_since"] == TODAY.isoformat()
    assert body["currency"] == "INR" and body["timezone"] == "Asia/Kolkata"
    assert body["days_remaining"] is None


def test_live_calendar_uses_the_business_closed_weekdays(live):
    sunday, saturday = date(2026, 3, 15), date(2026, 3, 14)
    assert calendar.planned_closed(sunday) and not calendar.planned_closed(saturday)
    with calendar.use_rules(calendar.DATASET_RULES):
        assert calendar.planned_closed(saturday) and not calendar.planned_closed(sunday)


# ---------- the one-way switch ----------


def test_live_setup_wipes_business_data_and_keeps_users(db, client, owner, headers_for, frozen, sim_clock,
                                                         make_user, make_product, add_history):
    demo = make_user(Role.INVENTORY_MANAGER, email="manager@stockwise.example.com")
    product = make_product(stock=5)
    add_history(product, date(2010, 6, 1), 3)
    r = client.post("/api/workspace/live-setup", headers=headers_for(owner), json={
        "confirm": "live", "settings": {"currency": "INR", "timezone": "Asia/Kolkata", "closed_weekdays": [6],
                                        "holiday_country": "IN", "holding_cost_rate": "0.25", "ordering_cost": "150"}})
    assert r.status_code == 200, r.text
    ws = r.json()["workspace"]
    assert ws["mode"] == "LIVE" and ws["setup_complete"] is False and ws["live_since"] == TODAY.isoformat()
    assert ws["counts"]["products"] == 0 and ws["currency"] == "INR"
    db.expire_all()
    assert db.scalar(select(func.count(Product.id))) == 0
    assert db.scalar(select(func.count(HistoricalSale.id))) == 0
    assert db.scalar(select(func.count(StockMovement.id))) == 0
    assert db.get(User, owner.id).is_active
    assert not db.get(User, demo.id).is_active  # public demo password: switched off
    s = db.get(AppSettings, 1)
    assert s.holding_cost_rate == Decimal("0.2500") and s.ordering_cost == Decimal("150.00")
    assert not s.holding_cost_is_synthetic and list(s.closed_weekdays) == [6]
    state = db.get(SimulationState, 1)
    assert state.mode == ClockMode.LIVE and state.start_date == TODAY and not state.is_running


@pytest.mark.parametrize("role", [Role.INVENTORY_MANAGER, Role.SALES_STAFF])
def test_only_the_owner_can_switch(client, make_user, headers_for, sim_clock, role):
    r = client.post("/api/workspace/live-setup", headers=headers_for(make_user(role)), json={"confirm": "LIVE"})
    assert r.status_code == 403


def test_live_setup_needs_the_typed_confirmation_and_valid_settings(client, owner, headers_for, sim_clock, frozen):
    h = headers_for(owner)
    assert client.post("/api/workspace/live-setup", headers=h, json={"confirm": "yes"}).json()["error"]["code"] \
        == "confirmation_required"
    bad_tz = {"confirm": "LIVE", "settings": {"timezone": "Mars/Olympus"}}
    assert client.post("/api/workspace/live-setup", headers=h, json=bad_tz).json()["error"]["code"] == "invalid_timezone"
    bad_country = {"confirm": "LIVE", "settings": {"holiday_country": "XX"}}
    assert client.post("/api/workspace/live-setup", headers=h, json=bad_country).json()["error"]["code"] \
        == "invalid_country"
    all_closed = {"confirm": "LIVE", "settings": {"closed_weekdays": [0, 1, 2, 3, 4, 5, 6]}}
    assert client.post("/api/workspace/live-setup", headers=h, json=all_closed).status_code == 422
    assert client.get("/api/simulation/clock", headers=h).json()["mode"] == "SIMULATION"


def test_the_switch_is_one_way(client, live, owner, headers_for):
    r = client.post("/api/workspace/live-setup", headers=headers_for(owner), json={"confirm": "LIVE"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_live"


def test_simulation_actions_are_blocked_in_live_mode(client, live, owner, make_user, headers_for):
    h = headers_for(owner)
    r = client.post("/api/simulation/advance", headers=h, json={"days": 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "live_mode"
    r = client.post("/api/simulation/start-date", headers=h, json={"start_date": "2011-02-01", "confirm": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "live_mode"
    with pytest.raises(ConflictError):
        db_runner.replay_day(live, TODAY)
    with pytest.raises(ConflictError):
        simulation_service.advance_days(live, 1)
    with pytest.raises(ConflictError):
        simulation_service.reset_timeline(live, START)


def test_switching_refuses_while_a_job_runs(db, owner, frozen, sim_clock):
    db.add(JobRun(type="analytics.market_basket", status=JobStatus.RUNNING, params={}))
    db.commit()
    with pytest.raises(ConflictError) as e:
        workspace_service.start_live_setup(db, owner, "LIVE", BusinessSettings())
    assert e.value.code == "jobs_running"
    db.expire_all()
    assert db.get(SimulationState, 1).mode == ClockMode.SIMULATION and not db.get(SimulationState, 1).is_running


def test_full_reset_returns_to_an_empty_simulation(client, live, owner, headers_for, make_product, monkeypatch):
    make_product(stock=3)
    r = client.post("/api/workspace/reset", headers=headers_for(owner), json={"confirm": "RESET", "reload_dataset": False})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["job"] is None and body["workspace"]["mode"] == "SIMULATION"
    assert body["workspace"]["counts"]["products"] == 0 and body["workspace"]["currency"] == "GBP"
    live.expire_all()
    state = live.get(SimulationState, 1)
    assert state.sim_date == settings.SIM_START_DATE and state.live_since is None
    assert live.get(User, owner.id).is_active
    assert live.get(AppSettings, 1).holding_cost_is_synthetic


def test_full_reset_says_how_to_reload_when_the_dataset_is_missing(client, live, owner, headers_for, monkeypatch):
    monkeypatch.setattr(workspace_service, "dataset_available", lambda: False)
    r = client.post("/api/workspace/reset", headers=headers_for(owner), json={"confirm": "RESET"})
    assert r.status_code == 202 and r.json()["job"] is None and "app.data.seed" in r.json()["message"]


def test_full_reset_needs_the_owner_and_the_word(client, live, owner, make_user, headers_for):
    assert client.post("/api/workspace/reset", headers=headers_for(make_user(Role.INVENTORY_MANAGER)),
                       json={"confirm": "RESET"}).status_code == 403
    r = client.post("/api/workspace/reset", headers=headers_for(owner), json={"confirm": "please"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "confirmation_required"


def test_cleared_tables_are_everything_but_users_settings_and_the_clock():
    from app.models import Base

    assert set(workspace_service.cleared_tables()) == set(Base.metadata.tables) - {"users", "app_settings", "simulation_state"}


# ---------- live data: day boundaries, currency, demand source ----------


def test_a_sale_after_midnight_india_time_counts_on_the_next_day(client, live, owner, headers_for, make_product):
    product = make_product(stock=10)
    # 00:30 on 11 March in India is still 10 March in UTC.
    add_sale(live, product, local(TODAY, 0, 30), qty=4, source=SaleSource.MANUAL)
    h = headers_for(owner)
    day = client.get("/api/sales", headers=h, params={"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()}).json()
    assert day["total"] == 1
    body = client.get("/api/analytics/sales", headers=h, params={
        "date_from": TODAY.isoformat(), "date_to": TODAY.isoformat(), "granularity": "day"}).json()
    assert body["totals"]["units"] == 4 and body["currency"] == "INR"


def test_live_demand_comes_from_recorded_sales_and_never_from_the_future(live, make_product, add_history):
    product = make_product(stock=10)
    add_history(product, TODAY - timedelta(days=2), 99)  # dataset table: ignored when live
    add_sale(live, product, local(TODAY - timedelta(days=2), 11), qty=5)
    add_sale(live, product, local(TODAY + timedelta(days=1), 11), qty=1000)  # tomorrow: never read
    daily = forecast_data.load_daily_demand(live, [product.id], TODAY)
    assert daily["units"].sum() == 5 and list(daily["day"]) == [TODAY - timedelta(days=2)]


def test_product_money_is_labelled_in_the_business_currency(client, live, owner, headers_for, make_product):
    product = make_product(stock=1)
    body = client.get(f"/api/products/{product.id}", headers=headers_for(owner)).json()
    assert body["currency"] == "INR"


def test_live_store_days_follow_sales_and_closed_weekdays(live, make_product):
    product = make_product(stock=10)
    sunday_with_sale, quiet_monday = date(2026, 3, 8), date(2026, 3, 9)
    add_sale(live, product, local(date(2026, 2, 28), 12))  # Saturday: first recorded day
    add_sale(live, product, local(sunday_with_sale, 12))
    calendar_service.rebuild_store_days(live)
    days = {d.day: d.is_open for d in live.scalars(select(StoreDay))}
    assert days[sunday_with_sale] is True  # a sale on a closed weekday means it opened
    assert days[quiet_monday] is True  # a quiet open day is still open
    assert days[date(2026, 3, 1)] is False  # a Sunday without sales
    assert min(days) == date(2026, 2, 28) and max(days) == TODAY


def test_live_orders_have_no_hidden_arrival_date(client, live, owner, headers_for, db):
    from app.models.supplier import Supplier

    supplier = Supplier(name="Local wholesaler", avg_lead_time_days=4, lead_time_std_days=1)
    live.add(supplier)
    live.commit()
    product = Product(sku="TEA-1", name="Tea", unit_price=Decimal("5"), unit_cost=Decimal("3"), supplier_id=supplier.id)
    live.add(product)
    live.commit()
    h = headers_for(owner)
    po = client.post("/api/purchase-orders", headers=h, json={
        "supplier_id": supplier.id, "items": [{"product_id": product.id, "quantity": 5}]}).json()
    client.post(f"/api/purchase-orders/{po['id']}/approve", headers=h)
    body = client.post(f"/api/purchase-orders/{po['id']}/mark-ordered", headers=h).json()
    assert body["expected_arrival"] == (TODAY + timedelta(days=4)).isoformat()
    from app.models.purchase_order import PurchaseOrder

    live.expire_all()
    assert live.get(PurchaseOrder, po["id"]).actual_arrival is None


# ---------- go live, the nightly refresh, forecast products ----------


def test_go_live_needs_a_product_and_the_owner(client, live, owner, make_user, headers_for, make_product):
    r = client.post("/api/workspace/go-live", headers=headers_for(owner))
    assert r.status_code == 400 and r.json()["error"]["code"] == "no_products"
    make_product(stock=1)
    assert client.post("/api/workspace/go-live", headers=headers_for(make_user(Role.INVENTORY_MANAGER))).status_code == 403
    assert client.post("/api/recommendations/refresh", headers=headers_for(owner)).json()["error"]["code"] \
        == "setup_not_complete"
    r = client.post("/api/workspace/go-live", headers=headers_for(owner))
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["workspace"]["setup_complete"] is True
    assert body["job"]["type"] == live_service.NIGHTLY_JOB and body["job"]["status"] == "SUCCEEDED"
    assert client.post("/api/workspace/go-live", headers=headers_for(owner)).status_code == 409


def test_nightly_records_closing_stock_of_every_finished_day(live, make_product):
    state = live.get(SimulationState, 1)
    state.live_since = TODAY - timedelta(days=3)
    state.setup_complete = True
    live.commit()
    product = make_product()
    live.add_all([
        StockMovement(product_id=product.id, change=10, reason=MovementReason.INITIAL, balance_after=10,
                      occurred_at=local(TODAY - timedelta(days=3), 9)),
        StockMovement(product_id=product.id, change=-4, reason=MovementReason.SALE, balance_after=6,
                      occurred_at=local(TODAY - timedelta(days=1), 15)),
        StockMovement(product_id=product.id, change=-1, reason=MovementReason.SALE, balance_after=5,
                      occurred_at=local(TODAY, 0, 10)),  # today: not part of any finished day
    ])
    live.get(Product, product.id).current_stock = 5
    live.commit()
    summary, _ = live_service.nightly(live)
    closing = {r.day: r.closing_stock for r in live.scalars(select(DailyStock).where(DailyStock.product_id == product.id))}
    assert closing == {TODAY - timedelta(days=3): 10, TODAY - timedelta(days=2): 10, TODAY - timedelta(days=1): 6}
    assert len(summary["closing_stock_days"]) == 3
    assert live_service.snapshot_finished_days(live) == []  # nothing new until tomorrow


def test_tick_queues_the_refresh_once_per_night_after_2am(live, frozen, make_product, monkeypatch, session_factory):
    make_product(stock=1)
    state = live.get(SimulationState, 1)
    state.setup_complete = True
    live.commit()
    frozen["t"] = local(TODAY, 1, 30)  # before 2 AM: not yet
    assert live_service.tick() is None
    frozen["t"] = local(TODAY, 2, 5)
    job_id = live_service.tick()
    assert job_id is not None
    assert live_service.tick() is None  # already done tonight
    frozen["t"] = local(TODAY + timedelta(days=1), 2, 5)
    assert live_service.tick() is not None  # the next night
    live.expire_all()
    jobs = live.scalars(select(JobRun).where(JobRun.type == live_service.NIGHTLY_JOB)).all()
    assert {j.params["for_date"] for j in jobs} == {TODAY.isoformat(), (TODAY + timedelta(days=1)).isoformat()}


def test_tick_does_nothing_in_simulation_or_during_setup(db, sim_clock, live):
    assert live_service.tick() is None  # live but not set up yet


def test_live_forecast_products_need_90_days_of_history(live, make_product):
    old_fast = make_product(sku="OLD-FAST")
    old_slow = make_product(sku="OLD-SLOW")
    new_fast = make_product(sku="NEW-FAST")
    add_sale(live, old_fast, local(TODAY - timedelta(days=200), 12), qty=50)
    add_sale(live, old_fast, local(TODAY - timedelta(days=1), 12), qty=50)
    add_sale(live, old_slow, local(TODAY - timedelta(days=89), 12), qty=2)  # exactly 90 days of history
    add_sale(live, new_fast, local(TODAY - timedelta(days=30), 12), qty=500)  # too new
    add_sale(live, new_fast, local(TODAY + timedelta(days=2), 12), qty=1)
    quiet_until_tomorrow = make_product(sku="QUIET")
    add_sale(live, quiet_until_tomorrow, local(TODAY - timedelta(days=120), 12), qty=1)
    add_sale(live, quiet_until_tomorrow, local(TODAY + timedelta(days=3), 12), qty=10_000)  # future: never read
    ids = forecast_service.select_live_forecast_products(live)
    assert ids == [old_fast.id, old_slow.id, quiet_until_tomorrow.id]
    live.expire_all()
    assert not live.get(Product, new_fast.id).is_forecast_product


def test_business_settings_can_change_in_live_mode_only(client, db, owner, headers_for, sim_clock, frozen):
    h = headers_for(owner)
    body = {"currency": "USD", "timezone": "America/New_York", "closed_weekdays": [], "holiday_country": "US",
            "holding_cost_rate": "0.3", "ordering_cost": "5"}
    assert client.put("/api/workspace/settings", headers=h, json=body).json()["error"]["code"] == "not_live"
    client.post("/api/workspace/live-setup", headers=h, json={"confirm": "LIVE"})
    r = client.put("/api/workspace/settings", headers=h, json=body)
    assert r.status_code == 200 and r.json()["currency"] == "USD" and r.json()["timezone"] == "America/New_York"
    # 20:00 UTC on 10 March is 16:00 on the 10th in New York.
    assert client.get("/api/simulation/clock", headers=h).json()["today"] == "2026-03-10"


def test_workspace_options_list_time_zones_and_countries(client, owner, headers_for, sim_clock):
    body = client.get("/api/workspace/options", headers=headers_for(owner)).json()
    assert "Asia/Kolkata" in body["timezones"] and "IN" in body["holiday_countries"] and "INR" in body["common_currencies"]


def test_short_live_history_is_not_padded_with_empty_days(live, make_product):
    """A business with two days of records: the 28-open-day average uses those two
    days, not 26 invented zero days before its data began."""
    product = make_product(stock=40)
    add_sale(live, product, local(TODAY - timedelta(days=1), 12), qty=6)
    add_sale(live, product, local(TODAY, 0, 20), qty=2)
    calendar_service.rebuild_store_days(live)
    days = calendar_service.last_open_days(live, TODAY, 28)
    assert days == [TODAY, TODAY - timedelta(days=1)]
    assert calendar_service.open_days_between(live, TODAY - timedelta(days=60), TODAY) == 2
    from app.services import decision_inputs

    demand = decision_inputs._moving_average_demand(live, TODAY, [product.id], {})
    assert demand[product.id].p50.max() == pytest.approx(4.0)  # (6 + 2) / 2 open days


def test_what_if_works_in_the_business_currency(client, live, owner, headers_for, make_product):
    # The what-if schemas once accepted only GBP, so a live workspace in INR got a 500.
    product = make_product(stock=5)
    for back in range(1, 15):
        add_sale(live, product, local(TODAY - timedelta(days=back), 11), qty=2)
    h = headers_for(owner)
    d = client.get("/api/what-if/defaults", params={"product_id": product.id}, headers=h)
    assert d.status_code == 200, d.text
    assert d.json()["currency"] == "INR"
    r = client.post("/api/what-if", json={"product_id": product.id, "quantities": [0, 10], "period_days": 7}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["currency"] == "INR"
