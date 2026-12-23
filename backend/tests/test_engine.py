"""The replay engine is pure, so these tests need no database."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.simulation.engine import (
    Arrival,
    DayState,
    DemandLine,
    OrderRequest,
    simulate_day,
)

DAY = date(2011, 1, 4)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2011, 1, 4, hour, minute, tzinfo=timezone.utc)


def demand(product: int, qty: int, hour: int = 10, minute: int = 0, invoice: str = "INV", price="2.00"):
    return DemandLine(product, qty, Decimal(price), invoice, at(hour, minute))


def test_sales_capped_at_stock_and_rest_is_lost():
    result = simulate_day(DAY, {1: 5}, [], [demand(1, 8)])
    assert [(s.product_id, s.quantity) for s in result.fulfilled] == [(1, 5)]
    assert [(lost.product_id, lost.quantity) for lost in result.lost] == [(1, 3)]
    assert result.end_stock == {1: 0}


def test_deliveries_arrive_before_sales():
    result = simulate_day(DAY, {1: 0}, [Arrival(7, 1, 10)], [demand(1, 4, hour=8)])
    assert result.units_received == 10
    assert result.units_sold == 4
    assert result.lost == []
    assert result.end_stock[1] == 6


def test_demand_is_filled_in_time_order():
    lines = [demand(1, 3, hour=15, invoice="LATE"), demand(1, 3, hour=9, invoice="EARLY")]
    result = simulate_day(DAY, {1: 4}, [], lines)
    assert [(s.invoice_no, s.quantity) for s in result.fulfilled] == [("EARLY", 3), ("LATE", 1)]
    assert [(lost.invoice_no, lost.quantity) for lost in result.lost] == [("LATE", 2)]


def test_partial_fulfilment_keeps_price_and_invoice():
    result = simulate_day(DAY, {1: 2}, [], [demand(1, 5, invoice="536365", price="3.39")])
    sale, lost = result.fulfilled[0], result.lost[0]
    assert (sale.quantity, sale.unit_price, sale.invoice_no) == (2, Decimal("3.39"), "536365")
    assert (lost.quantity, lost.unit_price, lost.invoice_no) == (3, Decimal("3.39"), "536365")
    assert lost.lost_revenue == Decimal("10.17")


def test_no_stock_means_everything_lost_and_no_sale_rows():
    result = simulate_day(DAY, {}, [], [demand(9, 2)])
    assert result.fulfilled == []
    assert result.units_lost == 2
    assert result.end_stock == {9: 0}


def test_products_are_independent():
    result = simulate_day(DAY, {1: 10, 2: 1}, [], [demand(1, 4), demand(2, 3)])
    assert result.end_stock == {1: 6, 2: 0}
    assert result.units_lost == 2


def test_input_stock_is_not_mutated():
    stock = {1: 5}
    simulate_day(DAY, stock, [Arrival(1, 1, 3)], [demand(1, 8)])
    assert stock == {1: 5}


def test_quiet_day_changes_nothing():
    result = simulate_day(DAY, {1: 5}, [], [])
    assert result.end_stock == {1: 5}
    assert (result.units_sold, result.units_lost, result.units_received) == (0, 0, 0)


def test_policy_sees_end_of_day_state_and_can_request_orders():
    seen: list[DayState] = []

    def reorder_when_empty(state: DayState) -> list[OrderRequest]:
        seen.append(state)
        return [OrderRequest(pid, 10) for pid, qty in state.stock.items() if qty == 0]

    result = simulate_day(DAY, {1: 2, 2: 5}, [], [demand(1, 2)], policy=reorder_when_empty)
    assert seen[0].day == DAY
    assert seen[0].stock == {1: 0, 2: 5}
    assert result.order_requests == [OrderRequest(1, 10)]


def test_default_policy_orders_nothing():
    assert simulate_day(DAY, {1: 0}, [], [demand(1, 1)]).order_requests == []


@pytest.mark.parametrize("bad_qty", [0, -1])
def test_rejects_non_positive_quantities(bad_qty):
    with pytest.raises(ValueError):
        simulate_day(DAY, {1: 5}, [], [demand(1, bad_qty)])
    with pytest.raises(ValueError):
        simulate_day(DAY, {1: 5}, [Arrival(1, 1, bad_qty)], [])
