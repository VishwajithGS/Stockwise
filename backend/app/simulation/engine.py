"""The daily replay engine. Pure: no database, no clock, no randomness.

The live simulation clock (app/simulation/db_runner.py) and the Phase 6
backtesting engine both call simulate_day(), so the replay rules exist once.

One simulated day, in order:
  1. Deliveries arriving today are added to stock (they arrive before the shop opens).
  2. Each demand line (a real historical sales line) is filled from stock in time
     order. A line may be partly filled; the unmet part becomes a lost sale.
  3. The ordering policy looks at end-of-day stock and may request orders. The
     live clock uses NoOpPolicy (people place purchase orders); backtesting plugs
     strategies in here.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class DemandLine:
    """One historical sales line: what a customer wanted to buy."""

    product_id: int
    quantity: int
    unit_price: Decimal
    invoice_no: str | None
    sold_at: datetime


@dataclass(frozen=True)
class Arrival:
    """Stock arriving today from a purchase order."""

    purchase_order_id: int
    product_id: int
    quantity: int


@dataclass(frozen=True)
class FulfilledSale:
    product_id: int
    quantity: int
    unit_price: Decimal
    invoice_no: str | None
    sold_at: datetime


@dataclass(frozen=True)
class LostDemand:
    product_id: int
    quantity: int
    unit_price: Decimal
    invoice_no: str | None
    demand_at: datetime

    @property
    def lost_revenue(self) -> Decimal:
        return (self.unit_price * self.quantity).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class OrderRequest:
    """An order the policy wants to place (used by backtesting, Phase 6)."""

    product_id: int
    quantity: int


@dataclass(frozen=True)
class DayState:
    """What an ordering policy may look at: today's date, end-of-day stock and
    what happened today. Never anything from a later day."""

    day: date
    stock: Mapping[int, int]
    fulfilled: Sequence[FulfilledSale]
    lost: Sequence[LostDemand]


class OrderingPolicy(Protocol):
    def __call__(self, state: DayState) -> list[OrderRequest]: ...


class NoOpPolicy:
    """Places no orders. The live clock uses this: people raise purchase orders."""

    def __call__(self, state: DayState) -> list[OrderRequest]:
        return []


NO_POLICY = NoOpPolicy()


@dataclass(frozen=True)
class DayResult:
    day: date
    received: list[Arrival] = field(default_factory=list)
    fulfilled: list[FulfilledSale] = field(default_factory=list)
    lost: list[LostDemand] = field(default_factory=list)
    end_stock: dict[int, int] = field(default_factory=dict)
    order_requests: list[OrderRequest] = field(default_factory=list)

    @property
    def units_sold(self) -> int:
        return sum(s.quantity for s in self.fulfilled)

    @property
    def units_lost(self) -> int:
        return sum(lost.quantity for lost in self.lost)

    @property
    def units_received(self) -> int:
        return sum(a.quantity for a in self.received)


def simulate_day(
    day: date,
    stock: Mapping[int, int],
    arrivals: Sequence[Arrival],
    demand_lines: Sequence[DemandLine],
    policy: OrderingPolicy = NO_POLICY,
) -> DayResult:
    """Replay one day. `stock` is not modified; the new levels are in end_stock.

    Products missing from `stock` start the day at 0. end_stock covers every
    product in `stock`, in `arrivals` or in `demand_lines`.
    """
    level: dict[int, int] = dict(stock)

    received: list[Arrival] = []
    for arrival in arrivals:
        if arrival.quantity <= 0:
            raise ValueError(f"Arrival quantity must be positive: {arrival}")
        level[arrival.product_id] = level.get(arrival.product_id, 0) + arrival.quantity
        received.append(arrival)

    fulfilled: list[FulfilledSale] = []
    lost: list[LostDemand] = []
    # Stable sort: lines with the same timestamp keep their given order.
    for line in sorted(demand_lines, key=lambda d: d.sold_at):
        if line.quantity <= 0:
            raise ValueError(f"Demand quantity must be positive: {line}")
        available = level.setdefault(line.product_id, 0)
        sold = min(available, line.quantity)
        if sold:
            level[line.product_id] = available - sold
            fulfilled.append(
                FulfilledSale(line.product_id, sold, line.unit_price, line.invoice_no, line.sold_at)
            )
        if sold < line.quantity:
            lost.append(
                LostDemand(
                    line.product_id,
                    line.quantity - sold,
                    line.unit_price,
                    line.invoice_no,
                    line.sold_at,
                )
            )

    orders = policy(DayState(day=day, stock=dict(level), fulfilled=fulfilled, lost=lost))
    return DayResult(
        day=day,
        received=received,
        fulfilled=fulfilled,
        lost=lost,
        end_stock=level,
        order_requests=list(orders),
    )
