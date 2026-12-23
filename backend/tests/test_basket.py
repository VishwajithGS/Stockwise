"""Market basket analysis: pure mining functions, the job, storage, serving, and
no use of invoices after simulated today."""

from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import func, select

from app.ml import basket
from app.ml.basket import RULE_COLUMNS, BasketParams
from app.models import HistoricalSale, JobRun, JobStatus, Role, SimulationState
from app.models.analytics import AssociationRule
from app.services import basket_service, clock_service, simulation_service
from tests.conftest import START, at

TODAY = date(2011, 3, 2)
LOOSE = {"min_product_invoices": 1, "min_support": 0.05, "min_confidence": 0.2, "min_lift": 1.0}


def lines(*baskets: list[int]) -> pd.DataFrame:
    return pd.DataFrame(
        [(f"I{n}", pid) for n, items in enumerate(baskets, 1) for pid in items],
        columns=["invoice_no", "product_id"],
    )


# ---------- pure ----------


class TestBuildBaskets:
    def test_one_hot_with_rare_products_dropped_and_empty_baskets_kept(self):
        b = basket.build_baskets(lines([1, 2], [1, 2], [1], [3]), min_product_invoices=2)
        assert b.n_baskets == 4
        assert b.n_products == 2 and b.n_products_seen == 3
        assert list(b.onehot.columns) == [1, 2]
        assert b.onehot.dtypes.eq(bool).all()
        assert b.onehot.loc["I4"].tolist() == [False, False]  # only product 3: kept, empty
        assert b.onehot.loc["I1"].tolist() == [True, True]

    def test_duplicate_lines_count_once(self):
        b = basket.build_baskets(lines([1, 1, 2]), min_product_invoices=1)
        assert b.n_lines == 2 and b.onehot.loc["I1"].tolist() == [True, True]

    def test_nothing_frequent_enough(self):
        b = basket.build_baskets(lines([1], [2]), min_product_invoices=5)
        assert b.n_products == 0 and b.n_baskets == 2


class TestMineRules:
    # 10 baskets: A+B together 4 times, A alone once, B alone once, C alone 4 times.
    DATA = lines(*([[1, 2]] * 4), [1], [2], *([[3]] * 4))

    def mine(self, **over) -> pd.DataFrame:
        params = BasketParams(**{**LOOSE, **over})
        return basket.mine_rules(basket.build_baskets(self.DATA, params.min_product_invoices), params)

    def test_output_format_and_metrics(self):
        rules = self.mine()
        assert list(rules.columns) == RULE_COLUMNS
        assert rules[["antecedents", "consequents"]].values.tolist() == [[(1,), (2,)], [(2,), (1,)]]
        first = rules.iloc[0]
        assert first["size"] == 2
        assert first["support"] == pytest.approx(0.4)  # 4 of 10 baskets
        assert first["confidence"] == pytest.approx(0.8)  # 4 of the 5 baskets with A
        assert first["lift"] == pytest.approx(0.8 / 0.5)
        assert first["antecedent_support"] == pytest.approx(0.5)
        assert first["conviction"] == pytest.approx((1 - 0.5) / (1 - 0.8))

    def test_thresholds(self):
        assert self.mine(min_lift=2.0).empty
        assert self.mine(min_confidence=0.9).empty
        assert self.mine(min_support=0.5).empty
        assert len(self.mine(max_rules=1)) == 1

    def test_empty_inputs_keep_the_columns(self):
        empty = basket.mine_rules(basket.build_baskets(lines(), 1), BasketParams(**LOOSE))
        assert empty.empty and list(empty.columns) == RULE_COLUMNS
        single = basket.mine_rules(basket.build_baskets(lines([1], [1]), 1), BasketParams(**LOOSE))
        assert single.empty

    def test_three_item_rules_and_ordering(self):
        data = lines(*([[1, 2, 3]] * 5), *([[4]] * 5))
        rules = basket.mine_rules(basket.build_baskets(data, 1), BasketParams(**LOOSE, max_len=3))
        assert rules["size"].max() == 3
        assert rules["lift"].is_monotonic_decreasing
        two = basket.mine_rules(basket.build_baskets(data, 1), BasketParams(**LOOSE, max_len=2))
        assert two["size"].max() == 2


# ---------- database ----------


@pytest.fixture
def clock(db):
    def _set(today: date = TODAY, start: date = date(2011, 1, 3), timeline_id: int = 0) -> None:
        db.merge(SimulationState(id=1, sim_date=today, start_date=start, timeline_id=timeline_id))
        db.commit()

    _set()
    return _set


@pytest.fixture
def invoice(db):
    def _invoice(no: str, when, *products) -> None:
        for p in products:
            db.add(HistoricalSale(product_id=p.id, invoice_no=no, sold_at=when, quantity=1, unit_price=Decimal("1")))
        db.commit()

    return _invoice


@pytest.fixture
def shop(make_product, invoice, clock):
    """A and B are bought together up to today. C and D are only bought together
    after today: a rule between them would mean future data leaked in."""
    a, b, c, d = (make_product(sku=s, name=f"Item {s}") for s in "ABCD")
    for i in range(5):
        invoice(f"AB{i}", at(TODAY - timedelta(days=10 + i)), a, b)
    invoice("AB-late", at(TODAY, 23, 30), a, b)  # still today: counts
    invoice("A1", at(TODAY - timedelta(days=3)), a)
    invoice("C1", at(TODAY - timedelta(days=3)), c)
    invoice("D1", at(TODAY - timedelta(days=4)), d)
    invoice("C2", at(TODAY - timedelta(days=5)), c)
    for i in range(20):
        invoice(f"CD{i}", at(TODAY + timedelta(days=1 + i)), c, d)
    invoice("CD-old", at(TODAY - timedelta(days=365)), c, d)  # one day before the window
    return {"A": a, "B": b, "C": c, "D": d}


def manager(make_user, headers_for):
    return headers_for(make_user(Role.INVENTORY_MANAGER))


def run_api(client, h, **body):
    r = client.post("/api/analytics/basket/run", json={**LOOSE, **body}, headers=h)
    assert r.status_code == 202, r.text
    return r.json()


def test_loader_reads_only_the_window_up_to_today(db, shop):
    df = basket.load_invoice_lines(db, TODAY, 365)
    assert set(df["invoice_no"]) == {f"AB{i}" for i in range(5)} | {"AB-late", "A1", "C1", "D1", "C2"}


def test_run_stores_rules_for_today_and_ignores_future_invoices(client, db, make_user, headers_for, shop):
    job = run_api(client, manager(make_user, headers_for))
    assert job["status"] == "SUCCEEDED", job["error"]
    result = job["result"]
    assert result["computed_for"] == TODAY.isoformat()
    assert result["baskets"] == 10 and result["window_to"] == TODAY.isoformat()

    a, b, c, d = (shop[k].id for k in "ABCD")
    rules = db.scalars(select(AssociationRule)).all()
    assert rules and all(r.job_id == job["id"] and r.computed_for == TODAY for r in rules)
    pairs = {(tuple(r.antecedent_ids), tuple(r.consequent_ids)) for r in rules}
    assert ((a,), (b,)) in pairs
    # 21 future invoices pair C with D; none of them may show up.
    assert not any({c, d} <= set(ant) | set(con) for ant, con in pairs)


def test_rules_api_search_sort_and_frequently_bought_with(client, make_user, headers_for, shop):
    h = manager(make_user, headers_for)
    run_api(client, h)
    r = client.get("/api/analytics/basket/rules", params={"sort": "-confidence"}, headers=h).json()
    assert r["computed_for"] == TODAY.isoformat() and r["total"] >= 2
    confidences = [x["confidence"] for x in r["items"]]
    assert confidences == sorted(confidences, reverse=True)
    first = r["items"][0]
    assert {"sku", "name", "is_active"} <= set(first["antecedents"][0])

    found = client.get("/api/analytics/basket/rules", params={"search": "item b"}, headers=h).json()
    assert found["total"] >= 1
    assert all(
        any(p["sku"] == "B" for p in x["antecedents"] + x["consequents"]) for x in found["items"]
    )
    assert client.get("/api/analytics/basket/rules", params={"search": "zzz"}, headers=h).json()["total"] == 0
    assert client.get("/api/analytics/basket/rules", params={"sort": "name"}, headers=h).status_code == 400

    fbw = client.get(f"/api/products/{shop['A'].id}/frequently-bought-with", headers=h).json()
    assert [x["consequents"][0]["sku"] for x in fbw["items"]] == ["B"]
    assert all(len(x["antecedents"]) == 1 and x["antecedents"][0]["sku"] == "A" for x in fbw["items"])
    assert client.get("/api/products/999999/frequently-bought-with", headers=h).status_code == 404


def test_status_and_staleness(client, make_user, headers_for, shop, clock):
    h = manager(make_user, headers_for)
    before = client.get("/api/analytics/basket", headers=h).json()
    assert before["latest_run"] is None and before["defaults"]["min_support"] == 0.01
    job = run_api(client, h)
    s = client.get("/api/analytics/basket", headers=h).json()
    assert s["latest_run"]["id"] == job["id"] and s["computed_for"] == TODAY.isoformat()
    assert s["is_stale"] is False and s["summary"]["rules"] >= 2
    clock(TODAY + timedelta(days=1))
    assert client.get("/api/analytics/basket", headers=h).json()["is_stale"] is True


def test_rules_computed_for_a_later_date_are_never_served(client, db, make_user, headers_for, shop, clock):
    h = manager(make_user, headers_for)
    run_api(client, h)
    clock(TODAY - timedelta(days=1))  # the clock is now before the run's cutoff
    assert client.get("/api/analytics/basket", headers=h).json()["latest_run"] is None
    assert client.get("/api/analytics/basket/rules", headers=h).json()["items"] == []
    fbw = client.get(f"/api/products/{shop['A'].id}/frequently-bought-with", headers=h).json()
    assert fbw["items"] == [] and fbw["computed_for"] is None


def test_rules_from_another_timeline_are_never_served(client, make_user, headers_for, shop, clock):
    h = manager(make_user, headers_for)
    run_api(client, h)
    clock(TODAY, timeline_id=1)
    assert client.get("/api/analytics/basket/rules", headers=h).json()["total"] == 0


def test_new_timeline_deletes_rules(client, db, make_user, headers_for, shop, history_span):
    run_api(client, manager(make_user, headers_for))
    assert db.scalar(select(func.count()).select_from(AssociationRule)) > 0
    simulation_service.set_start_date(db, START)
    assert db.scalar(select(func.count()).select_from(AssociationRule)) == 0


def test_only_the_newest_runs_keep_their_rules(db, shop):
    job_ids = []
    for _ in range(basket_service.KEEP_RUNS + 2):
        job = JobRun(type=basket_service.BASKET_JOB, status=JobStatus.RUNNING, params={})
        db.add(job)
        db.commit()
        basket_service.run(db, job.id, BasketParams(**LOOSE))
        job_ids.append(job.id)
    kept = set(db.scalars(select(AssociationRule.job_id).distinct()))
    assert kept == set(job_ids[-basket_service.KEEP_RUNS:])


def test_run_refused_while_the_clock_is_busy(client, db, make_user, headers_for, shop):
    clock_service.try_claim_lock(db)
    db.commit()
    r = client.post("/api/analytics/basket/run", json=LOOSE, headers=manager(make_user, headers_for))
    assert r.status_code == 409 and r.json()["error"]["code"] == "clock_busy"


def test_run_parameters_are_validated(client, make_user, headers_for, shop):
    h = manager(make_user, headers_for)
    assert client.post("/api/analytics/basket/run", json={"min_support": 0}, headers=h).status_code == 422
    assert client.post("/api/analytics/basket/run", json={"max_len": 9}, headers=h).status_code == 422
    assert client.post("/api/analytics/basket/run", json={"surprise": 1}, headers=h).status_code == 422
    # No body: the defaults (strict for 10 baskets, so no rules, but it succeeds).
    r = client.post("/api/analytics/basket/run", headers=h)
    assert r.status_code == 202 and r.json()["status"] == "SUCCEEDED"
    assert r.json()["result"]["params"] == BasketParams().as_dict()


@pytest.mark.parametrize(("role", "expected"), [(Role.SALES_STAFF, 403), (Role.INVENTORY_MANAGER, 200), (Role.OWNER, 200)])
def test_roles(client, make_user, headers_for, shop, role, expected):
    h = headers_for(make_user(role))
    assert client.get("/api/analytics/basket", headers=h).status_code == expected
    assert client.get("/api/analytics/basket/rules", headers=h).status_code == expected
    assert client.get(f"/api/products/{shop['A'].id}/frequently-bought-with", headers=h).status_code == expected
    run = client.post("/api/analytics/basket/run", json=LOOSE, headers=h)
    assert run.status_code == (403 if expected == 403 else 202)
