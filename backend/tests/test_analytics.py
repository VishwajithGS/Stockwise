"""Analytics: sales, financial, inventory health and seasonality.

Rows are inserted directly, so each figure can be checked by hand. Rows dated
after simulated today are added on purpose: no figure may include them.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import Category, LostSale, Role, Sale, SaleSource, SimulationState
from app.models.analytics import DailyStock, StoreDay
from app.services import analytics_service, calendar_service, clock_service, simulation_service
from app.services.analytics_service import Filters
from tests.conftest import START, at

TODAY = date(2011, 3, 2)  # a Wednesday
TIMELINE_START = date(2011, 2, 1)
WEEK_AGO = TODAY - timedelta(days=6)


def d(offset: int) -> date:
    return TODAY + timedelta(days=offset)


@pytest.fixture
def clock(db):
    def _set(today: date = TODAY, start: date = TIMELINE_START) -> None:
        db.merge(SimulationState(id=1, sim_date=today, start_date=start))
        db.commit()

    _set()
    return _set


@pytest.fixture
def sale(db):
    seq = iter(range(1, 10_000))

    def _sale(product, day: date, qty: int, price: str | None = None, *, hour: int = 12,
              invoice: str | None = None, source: SaleSource = SaleSource.SIMULATED) -> None:
        db.add(
            Sale(
                product_id=product.id,
                quantity=qty,
                unit_price=Decimal(price) if price else product.unit_price,
                invoice_no=invoice or f"INV{next(seq)}",
                sold_at=at(day, hour),
                source=source,
            )
        )
        db.commit()

    return _sale


@pytest.fixture
def lost(db):
    def _lost(product, day: date, qty: int, price: str = "2.50") -> None:
        db.add(
            LostSale(
                product_id=product.id, occurred_on=day, demand_at=at(day), quantity=qty,
                unit_price=Decimal(price), invoice_no="L", lost_revenue=Decimal(price) * qty,
            )
        )
        db.commit()

    return _lost


@pytest.fixture
def closing(db):
    def _closing(product, day: date, stock: int) -> None:
        db.merge(DailyStock(day=day, product_id=product.id, closing_stock=stock))
        db.commit()

    return _closing


def close_store(db, *days: date) -> None:
    for day in days:
        db.merge(StoreDay(day=day, is_open=False))
    db.commit()


def week(db) -> dict:
    return analytics_service.sales_analytics(db, date_from=WEEK_AGO, date_to=TODAY, filters=Filters())


# ---------- sales ----------


class TestSales:
    @pytest.fixture
    def a(self, make_product, clock):
        return make_product(sku="A", unit_price=Decimal("2.50"), unit_cost=Decimal("1.00"))

    def test_totals_and_growth_vs_previous_period(self, db, a, sale):
        sale(a, d(-1), 4)  # 10.00
        sale(a, d(0), 2)  # 5.00
        sale(a, d(-8), 3)  # previous period: 7.50
        r = week(db)
        assert r["totals"]["revenue"] == Decimal("15.00")
        assert (r["totals"]["units"], r["totals"]["lines"], r["totals"]["invoices"]) == (6, 2, 2)
        assert r["previous_totals"]["revenue"] == Decimal("7.50")
        assert r["previous_period"]["date_from"] == d(-13) and r["previous_period"]["date_to"] == d(-7)
        assert r["growth"]["revenue"] == pytest.approx(1.0)
        assert r["growth"]["units"] == pytest.approx(1.0)

    def test_growth_is_null_without_a_previous_period(self, db, a, sale):
        sale(a, d(0), 2)
        assert week(db)["growth"]["revenue"] is None

    def test_future_sales_are_never_counted(self, db, a, sale):
        sale(a, d(0), 2)
        sale(a, d(1), 1000)  # after simulated today
        r = analytics_service.sales_analytics(db, date_from=WEEK_AGO, date_to=d(30), filters=Filters())
        assert r["period"]["date_to"] == TODAY  # clamped
        assert r["totals"]["units"] == 2
        assert [p["period_start"] for p in r["series"]][-1] == TODAY
        assert r["top_products"][0]["units"] == 2

    def test_default_period_is_90_days_to_today(self, db, a):
        r = analytics_service.sales_analytics(db, date_from=None, date_to=None, filters=Filters())
        assert (r["period"]["date_from"], r["period"]["date_to"], r["period"]["days"]) == (d(-89), TODAY, 90)

    def test_average_per_open_day_ignores_closed_days(self, db, a, sale):
        sale(a, d(-1), 4)
        sale(a, d(0), 2)
        close_store(db, d(-4))  # Saturday 26 Feb
        r = week(db)
        assert r["period"]["open_days"] == 6
        assert r["totals"]["avg_revenue_per_open_day"] == Decimal("2.50")  # 15.00 / 6
        closed = next(p for p in r["series"] if p["period_start"] == d(-4))
        assert (closed["open_days"], closed["days"]) == (0, 1)

    def test_daily_series_is_zero_filled(self, db, a, sale):
        sale(a, d(-1), 4)
        r = week(db)
        assert len(r["series"]) == 7
        assert [p["revenue"] for p in r["series"]][-2:] == [Decimal("10.00"), Decimal("0.00")]

    def test_weeks_start_on_monday_and_months_on_the_first(self, db, a, sale):
        sale(a, d(-2), 1)  # Mon 28 Feb
        sale(a, d(-3), 1)  # Sun 27 Feb
        weekly = analytics_service.sales_analytics(
            db, date_from=d(-9), date_to=TODAY, filters=Filters(), granularity="week"
        )
        assert [(p["period_start"], p["units"]) for p in weekly["series"]] == [
            (date(2011, 2, 21), 1), (date(2011, 2, 28), 1),
        ]
        monthly = analytics_service.sales_analytics(
            db, date_from=d(-9), date_to=TODAY, filters=Filters(), granularity="month"
        )
        assert [(p["period_start"], p["units"]) for p in monthly["series"]] == [
            (date(2011, 2, 1), 2), (date(2011, 3, 1), 0),
        ]

    def test_filters_and_top_lists(self, db, a, sale, make_product):
        cat = Category(name="Candles")
        db.add(cat)
        db.commit()
        b = make_product(sku="B", unit_price=Decimal("10.00"), category_id=cat.id)
        sale(a, d(0), 2)  # 5.00, uncategorised
        sale(b, d(0), 3)  # 30.00
        r = week(db)
        assert [p["sku"] for p in r["top_products"]] == ["B", "A"]
        assert r["top_products"][0]["share"] == pytest.approx(30 / 35)
        assert [(c["name"], c["revenue"]) for c in r["top_categories"]] == [
            ("Candles", Decimal("30.00")), ("Uncategorised", Decimal("5.00")),
        ]
        by_cat = analytics_service.sales_analytics(db, date_from=WEEK_AGO, date_to=TODAY, filters=Filters(category_id=cat.id))
        assert by_cat["totals"]["revenue"] == Decimal("30.00")
        by_product = analytics_service.sales_analytics(db, date_from=WEEK_AGO, date_to=TODAY, filters=Filters(product_id=a.id))
        assert by_product["totals"]["revenue"] == Decimal("5.00")

    def test_invalid_ranges(self, client, make_user, headers_for, a):
        h = headers_for(make_user(Role.SALES_STAFF))
        r = client.get("/api/analytics/sales", params={"date_from": "2011-03-05", "date_to": "2011-03-01"}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_date_range"
        # A start after today can't be clamped into a valid range either.
        r = client.get("/api/analytics/sales", params={"date_from": "2011-03-10"}, headers=h)
        assert r.status_code == 400
        assert client.get("/api/analytics/sales", params={"granularity": "year"}, headers=h).status_code == 422


@pytest.mark.parametrize(
    ("role", "sales", "manager_only"),
    [(Role.SALES_STAFF, 200, 403), (Role.INVENTORY_MANAGER, 200, 200), (Role.OWNER, 200, 200)],
)
def test_roles(client, make_user, headers_for, clock, role, sales, manager_only):
    h = headers_for(make_user(role))
    assert client.get("/api/analytics/sales", headers=h).status_code == sales
    assert client.get("/api/analytics/seasonality", headers=h).status_code == sales
    assert client.get("/api/analytics/financial", headers=h).status_code == manager_only
    assert client.get("/api/analytics/inventory-health", headers=h).status_code == manager_only
    assert client.get("/api/analytics/sales").status_code == 401


# ---------- financial ----------


class TestFinancial:
    @pytest.fixture
    def setup(self, db, make_product, clock, sale, lost, closing):
        a = make_product(sku="A", stock=10, unit_price=Decimal("2.50"), unit_cost=Decimal("1.00"))
        b = make_product(sku="B", stock=5, unit_price=Decimal("9.00"), unit_cost=Decimal("2.00"))
        sale(a, d(-1), 4)
        sale(a, d(0), 2)
        sale(a, d(2), 500)  # future
        lost(a, d(-1), 5)
        lost(a, d(1), 99)  # future
        for offset in range(-6, 0):
            closing(a, d(offset), 10)
            closing(b, d(offset), 5)
        closing(a, d(1), 100_000)  # future
        return a, b

    def test_profit_margin_and_lost_revenue(self, db, setup):
        r = analytics_service.financial_analytics(db, date_from=WEEK_AGO, date_to=d(5), filters=Filters())
        assert r["period"]["date_to"] == TODAY
        assert (r["revenue"], r["cogs"], r["gross_profit"]) == (Decimal("15.00"), Decimal("6.00"), Decimal("9.00"))
        assert r["gross_margin"] == pytest.approx(0.6)
        assert (r["lost_units"], r["lost_revenue"]) == (5, Decimal("12.50"))
        assert r["costs_are_synthetic"] and r["holding_cost_is_synthetic"]

    def test_inventory_value_and_holding_cost(self, db, setup):
        r = analytics_service.financial_analytics(db, date_from=WEEK_AGO, date_to=TODAY, filters=Filters())
        # Live stock today: 10 x 1.00 + 5 x 2.00.
        assert r["inventory_value"] == Decimal("20.00")
        assert r["inventory_value_date"] == TODAY
        # 6 closed days from daily_stock + today, 20.00 each.
        assert r["stock_days_covered"] == 7
        assert r["avg_inventory_value"] == Decimal("20.00")
        assert r["holding_cost_rate"] == Decimal("0.20")
        assert r["holding_cost_period"] == Decimal(140 * 0.2 / 365).quantize(Decimal("0.01"))
        assert r["holding_cost_annual"] == Decimal("4.00")

    def test_inventory_value_at_a_past_period_end_comes_from_daily_stock(self, db, setup):
        r = analytics_service.financial_analytics(db, date_from=WEEK_AGO, date_to=d(-2), filters=Filters())
        assert r["inventory_value"] == Decimal("20.00")
        assert r["inventory_value_date"] == d(-2)
        before = analytics_service.financial_analytics(
            db, date_from=date(2011, 1, 1), date_to=date(2011, 1, 20), filters=Filters()
        )
        assert before["inventory_value"] is None and before["holding_cost_period"] is None

    def test_slow_moving_capital(self, db, setup):
        r = analytics_service.financial_analytics(db, date_from=WEEK_AGO, date_to=TODAY, filters=Filters())
        # B never sold: DEAD, 5 x 2.00. A sells: healthy.
        assert r["slow_moving"]["products"] == 1
        assert r["slow_moving"]["value"] == r["slow_moving"]["dead_value"] == Decimal("10.00")


# ---------- inventory health ----------


class TestInventoryHealth:
    @pytest.fixture
    def products(self, db, make_product, clock, sale, lost, closing):
        healthy = make_product(sku="HEALTHY", stock=10)
        sale(healthy, d(-3), 6)  # 6 / 28 a day -> 46.7 days of cover (> 7 review period)
        low = make_product(sku="LOW", stock=0)
        sale(low, d(-10), 20)
        lost(low, d(-1), 4)
        for offset, stock in [(-3, 5), (-2, 0), (-1, 0)]:
            closing(low, d(offset), stock)
        over = make_product(sku="OVER", stock=1000)
        sale(over, d(-5), 28)  # 1 a day -> 1000 days
        dead = make_product(sku="DEAD", stock=3)
        sale(dead, d(1), 999)  # only in the future: still dead
        return {"healthy": healthy, "low": low, "over": over, "dead": dead}

    def rows(self, db, **kw) -> dict[str, dict]:
        r = analytics_service.inventory_health(db, filters=Filters(), page_size=100, **kw)
        return {row["sku"]: row for row in r["items"]}

    def test_statuses(self, db, products):
        rows = self.rows(db)
        assert {sku: r["status"].value for sku, r in rows.items()} == {
            "HEALTHY": "HEALTHY", "LOW": "LOW", "OVER": "OVERSTOCKED", "DEAD": "DEAD",
        }

    def test_metrics(self, db, products):
        rows = self.rows(db)
        h = rows["HEALTHY"]
        assert h["avg_daily_sales"] == pytest.approx(6 / 28, abs=1e-3)
        assert h["days_of_cover"] == pytest.approx(46.7)
        assert h["sell_through"] == pytest.approx(6 / 16, abs=1e-4)
        # Two closed-at-zero days plus today (open, stock 0).
        assert rows["LOW"]["stockout_days"] == 3
        assert rows["LOW"]["days_of_cover"] == 0
        assert rows["OVER"]["days_of_cover"] == 1000
        assert rows["DEAD"]["units_sold_recent"] == 0

    def test_turnover_uses_timeline_stock_levels(self, db, make_product, clock, sale, closing):
        p = make_product(sku="T", stock=10)
        for offset in range(-29, 0):
            closing(p, d(offset), 10)
        sale(p, d(-5), 30)
        row = self.rows(db)["T"]
        # 30 units / 10 average on hand over 30 timeline days, annualised.
        assert row["turnover"] == pytest.approx(30 / 10 * 365 / 30, rel=1e-3)

    def test_turnover_null_with_too_little_history(self, db, make_product, clock, sale):
        clock(TODAY, TODAY - timedelta(days=3))
        p = make_product(sku="T", stock=10)
        sale(p, d(-1), 3)
        assert self.rows(db)["T"]["turnover"] is None

    def test_summary_filter_search_and_sort(self, db, products):
        r = analytics_service.inventory_health(db, filters=Filters(), status=None, sort="-days_of_cover")
        assert {s["status"].value: s["products"] for s in r["summary"]} == {
            "HEALTHY": 1, "LOW": 1, "OVERSTOCKED": 1, "DEAD": 1,
        }
        # Products without days of cover (no recent sales) go last.
        assert [row["sku"] for row in r["items"]] == ["OVER", "HEALTHY", "LOW", "DEAD"]
        low_only = analytics_service.inventory_health(db, filters=Filters(), status=r["items"][2]["status"])
        assert [row["sku"] for row in low_only["items"]] == ["LOW"]
        assert low_only["summary"] == r["summary"]  # counts ignore the status filter
        found = analytics_service.inventory_health(db, filters=Filters(), search="ove")
        assert [row["sku"] for row in found["items"]] == ["OVER"]

    def test_inactive_products_are_left_out(self, db, products):
        products["dead"].is_active = False
        db.commit()
        assert "DEAD" not in self.rows(db)

    def test_api_validation(self, client, make_user, headers_for, products):
        h = headers_for(make_user(Role.INVENTORY_MANAGER))
        r = client.get("/api/analytics/inventory-health", params={"sort": "price"}, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_sort"
        r = client.get("/api/analytics/inventory-health", params={"status": "LOW"}, headers=h)
        assert r.status_code == 200 and [x["sku"] for x in r.json()["items"]] == ["LOW"]
        assert r.json()["windows"]["as_of"] == TODAY.isoformat()


# ---------- seasonality ----------


class TestSeasonality:
    @pytest.fixture
    def data(self, db, make_product, clock, sale):
        p = make_product(sku="S", unit_price=Decimal("1.00"))
        sale(p, date(2010, 1, 4), 10)  # Monday in January
        sale(p, date(2010, 11, 1), 30)  # Monday in November
        sale(p, date(2011, 2, 7), 5)
        sale(p, d(3), 1000)  # future
        saturdays = [date(2010, 1, 2) + timedelta(weeks=w) for w in range(70)]
        close_store(db, *[s for s in saturdays if s <= TODAY])
        return p

    def test_heatmap_monthly_and_peak(self, db, data):
        r = analytics_service.seasonality(db, date_from=date(2010, 1, 1), date_to=None, filters=Filters())
        assert r["period"]["date_to"] == TODAY
        cells = {(c["weekday"], c["month"]): c for c in r["heatmap"]}
        assert cells[(1, 11)]["revenue"] == Decimal("30.00")
        assert cells[(6, 1)]["open_days"] == 0 and cells[(6, 1)]["revenue_per_open_day"] is None
        assert sum(c["units"] for c in r["heatmap"]) == 45  # the future sale is not there
        years = {y["year"]: y for y in r["years"]}
        assert years[2010]["complete"] and not years[2011]["complete"]
        assert years[2010]["pre_christmas_share"] == pytest.approx(0.75)
        assert r["peak_month"] == 11
        nov = next(m for m in r["monthly"] if (m["year"], m["month"]) == (2010, 11))
        assert nov["open_days"] == 26  # 30 days less 4 Saturdays

    def test_default_range_starts_at_the_first_sale(self, db, data):
        r = analytics_service.seasonality(db, date_from=None, date_to=None, filters=Filters())
        assert r["period"]["date_from"] == date(2010, 1, 4)


# ---------- trading calendar ----------


def test_store_days_are_rebuilt_from_the_dataset(db, make_product, add_history):
    p = make_product()
    add_history(p, date(2011, 1, 3), 1)  # Monday
    add_history(p, date(2011, 1, 5), 1)  # Wednesday
    assert calendar_service.rebuild_store_days(db) == (3, 2)
    assert db.get(StoreDay, date(2011, 1, 4)).is_open is False
    assert calendar_service.open_days_between(db, date(2011, 1, 3), date(2011, 1, 6)) == 3
    assert calendar_service.last_open_days(db, date(2011, 1, 5), 2) == [date(2011, 1, 5), date(2011, 1, 3)]


# ---------- daily stock written by the replay ----------


def test_replay_records_closing_stock_and_reset_clears_it(db, make_product, add_history, history_span):
    p = make_product(sku="P")
    add_history(p, START - timedelta(days=10), 90)  # starting stock 14
    add_history(p, START + timedelta(days=1), 10)
    simulation_service.set_start_date(db, START)
    timeline = db.get(SimulationState, 1).timeline_id

    simulation_service.advance(db, 2)
    snapshots = dict(
        db.execute(select(DailyStock.day, DailyStock.closing_stock).where(DailyStock.product_id == p.id)).all()
    )
    # Day 0 closed at 14; day 1 sold 10 and closed at 4; day 2 (today) is not stored.
    assert snapshots == {START: 14, START + timedelta(days=1): 4}
    assert clock_service.get_today(db) == START + timedelta(days=2)

    simulation_service.set_start_date(db, START)
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(DailyStock)) == 0
    assert db.get(SimulationState, 1).timeline_id == timeline + 1
