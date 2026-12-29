"""Strategy backtesting (Phase 6). Pure: no database, no clock.

Replays real customer demand day by day through engine.simulate_day (the same
replay rules as the live clock) with an ordering strategy plugged into its policy
hook, entirely in memory. Nothing here reads or writes a table; the service
(services/backtest_service.py) loads the inputs and stores the results.

Identical setup for every strategy:
  - starting stock: ceil(14 x units in the 90 days before the period / 90), the
    Phase 2a rule, with nothing on order
  - the same demand lines (historical_sales), the same costs and review days
  - the same lead times: the k-th order of product p takes max(1, round(N(mean, std)))
    days, drawn with the seed [seed, p, k] whichever strategy places it
  - an order placed at the end of day d arrives at the start of day d + lead time,
    before that day's demand (the replay's own rule)

Strategies (all decide at the end of a day, after that day's demand):
  FIXED_THRESHOLD  checked daily: when stock + on order <= s, order Q. s and Q are
                   set in days of the product's average daily demand over the 90
                   days before the period, and stay fixed for the whole period.
  MA_ORDER_UP_TO   every R days: the Phase 5 order-up-to formula
                   (decisions.reorder) with a 28-open-day moving average as the
                   forecast and its spread as sigma (the Phase 5 fallback).
  ML_ORDER_UP_TO   every R days: the same formula with the Phase 4 model's p50 over
                   the protection period and its daily error std as sigma. The model
                   is retrained walk-forward; its forecasts arrive as ForecastSets.

Tuning: each strategy's setting is chosen on the tuning period only (lowest total
inventory cost), then run once on the test period.

No future data: strategies see demand only through a HistoryView bound to the
current day, which raises FutureDataError for any later day; a forecast set must be
made on or before the day it is used, by a model trained on or before that day.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from app.ml.calendar import planned_closed
from app.services import decisions
from app.simulation.engine import Arrival, DayState, DemandLine, OrderRequest, simulate_day

FIXED_THRESHOLD = "FIXED_THRESHOLD"
MA_ORDER_UP_TO = "MA_ORDER_UP_TO"
ML_ORDER_UP_TO = "ML_ORDER_UP_TO"
STRATEGIES = (FIXED_THRESHOLD, MA_ORDER_UP_TO, ML_ORDER_UP_TO)
LABELS = {
    FIXED_THRESHOLD: "Fixed threshold",
    MA_ORDER_UP_TO: "Moving-average order-up-to",
    ML_ORDER_UP_TO: "ML order-up-to",
}
IN_TEXT = {  # the labels inside a sentence
    FIXED_THRESHOLD: "the fixed threshold",
    MA_ORDER_UP_TO: "moving-average order-up-to",
    ML_ORDER_UP_TO: "ML order-up-to",
}

# Tuning grids. s and Q are in days of average demand. They reach high stock levels
# because a lost sale costs far more (the margin) than holding a unit for a week.
FIXED_GRID: tuple[dict, ...] = tuple(
    {"s_days": s, "q_days": q} for s in (7, 14, 21, 28, 42) for q in (14, 28, 42, 56, 84)
)
SERVICE_LEVEL_GRID: tuple[float, ...] = (0.80, 0.85, 0.90, 0.95, 0.98, 0.99, 0.995, 0.999)

DAYS_PER_YEAR = 365


class FutureDataError(RuntimeError):
    """A strategy or a forecast tried to use data from after the simulated day."""


# ---------- inputs ----------


@dataclass(frozen=True)
class ProductSpec:
    product_id: int
    unit_cost: float
    unit_price: float
    review_period_days: int = 7
    lead_time_mean: float = 7.0
    lead_time_std: float = 0.0

    @property
    def planned_lead_time(self) -> int:
        """The lead time a strategy plans with: the supplier's average, rounded up."""
        return decisions.lead_time_days(self.lead_time_mean)


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # inclusive

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("A period must end on or after its start.")

    @property
    def length(self) -> int:
        return (self.end - self.start).days + 1

    def days(self) -> list[date]:
        return [self.start + timedelta(days=i) for i in range(self.length)]


@dataclass(frozen=True)
class CostSettings:
    holding_cost_rate: float = 0.20  # per year, as a share of unit cost
    ordering_cost: float = 20.0  # per product order, in the business currency (GBP in simulation)


@dataclass(frozen=True)
class BacktestConfig:
    tuning: Period
    test: Period
    costs: CostSettings = field(default_factory=CostSettings)
    seed: int = 42
    starting_stock_days: int = 14
    starting_stock_window_days: int = 90
    fixed_grid: tuple[dict, ...] = FIXED_GRID
    service_levels: tuple[float, ...] = SERVICE_LEVEL_GRID

    def __post_init__(self) -> None:
        if self.test.start <= self.tuning.end:
            raise ValueError("The test period must start after the tuning period ends.")


class DemandHistory:
    """Real daily demand per product from first_day to last_day, the demand lines
    behind it, and which days the shop was open. Strategies read it only through
    view(today)."""

    def __init__(
        self,
        lines: Iterable[DemandLine],
        product_ids: Iterable[int],
        first_day: date,
        last_day: date,
        closed_days: Iterable[date] = (),
    ) -> None:
        self.first_day, self.last_day = first_day, last_day
        self.product_ids = [int(p) for p in product_ids]
        self._row = {pid: i for i, pid in enumerate(self.product_ids)}
        n_days = (last_day - first_day).days + 1
        self._units = np.zeros((len(self.product_ids), n_days))
        closed = set(closed_days)
        self._open_idx = np.array(
            [i for i in range(n_days) if first_day + timedelta(days=i) not in closed], dtype=int
        )
        by_day: dict[date, list[DemandLine]] = defaultdict(list)
        for line in lines:
            d = line.sold_at.date()
            if line.product_id in self._row and first_day <= d <= last_day:
                self._units[self._row[line.product_id], (d - first_day).days] += line.quantity
                by_day[d].append(line)
        self._lines = {d: sorted(v, key=lambda x: x.sold_at) for d, v in by_day.items()}

    def view(self, today: date) -> HistoryView:
        return HistoryView(self, today)

    def lines_on(self, day: date) -> list[DemandLine]:
        """The demand lines of one day: what the replay receives for that day."""
        return self._lines.get(day, [])

    def units_demanded(self, product_id: int, period: Period) -> float:
        """Total demand in a period (used for the identical-demand check, not by strategies)."""
        a, b = (period.start - self.first_day).days, (period.end - self.first_day).days
        return float(self._units[self._row[product_id], max(a, 0): b + 1].sum())


class HistoryView:
    """Demand as known at the end of `today`. Any read of a later day raises."""

    def __init__(self, history: DemandHistory, today: date) -> None:
        self._h, self.today = history, today

    def _check(self, day: date) -> None:
        if day > self.today:
            raise FutureDataError(f"Asked for demand on {day}, but the simulated day is {self.today}.")

    def units(self, product_id: int, start: date, end: date) -> float:
        """Units demanded from start to end (inclusive)."""
        self._check(end)
        h = self._h
        a = max((start - h.first_day).days, 0)
        b = (end - h.first_day).days
        if b < 0:
            return 0.0
        return float(h._units[h._row[product_id], a: b + 1].sum())

    def last_open_days(self, product_id: int, n: int, until: date | None = None) -> np.ndarray:
        """Demand on the n most recent open days on or before `until` (default today)."""
        until = until or self.today
        self._check(until)
        h = self._h
        k = int(np.searchsorted(h._open_idx, (until - h.first_day).days, side="right"))
        cols = h._open_idx[max(0, k - n): k]
        return h._units[h._row[product_id], cols]


@dataclass(frozen=True)
class ForecastSet:
    """Forecasts made at the end of forecast_day by a model trained up to model_cutoff:
    p50[product][i] is the forecast for forecast_day + i + 1."""

    forecast_day: date
    model_cutoff: date
    p50: Mapping[int, Sequence[float]]
    sigma: Mapping[int, float]

    def check(self, today: date) -> None:
        if self.forecast_day > today or self.model_cutoff > self.forecast_day:
            raise FutureDataError(
                f"Forecast made on {self.forecast_day} by a model trained to {self.model_cutoff} "
                f"used on {today}."
            )

    def over(self, product_id: int, today: date, n: int) -> float | None:
        """Expected units over the n days after today; None if the product has no forecast.
        Days beyond the stored horizon get the average forecast of the open days."""
        if product_id not in self.p50:
            return None
        v = np.asarray(self.p50[product_id], dtype=float)
        offset = (today - self.forecast_day).days
        part = v[offset: offset + n]
        missing = n - len(part)
        if missing <= 0:
            return float(part.sum())
        targets = [self.forecast_day + timedelta(days=i + 1) for i in range(len(v))]
        open_vals = [x for x, d in zip(v, targets) if not planned_closed(d)]
        mean_open = float(np.mean(open_vals)) if open_vals else 0.0
        tail = [today + timedelta(days=len(part) + i + 1) for i in range(missing)]
        return float(part.sum()) + mean_open * sum(not planned_closed(d) for d in tail)


ForecastProvider = Callable[[date], "ForecastSet | None"]


# ---------- shared rules ----------


def starting_stock(units_in_window: float, days: int = 14, window: int = 90) -> int:
    """The Phase 2a rule: ceil(days x units in the window / window)."""
    return int(math.ceil(days * units_in_window / window - 1e-9)) if units_in_window > 0 else 0


def draw_lead_time(seed: int, product_id: int, k: int, mean: float, std: float) -> int:
    """Lead time of the k-th order (0-based) of a product. The same for every strategy."""
    rng = np.random.default_rng([seed, product_id, k])
    return max(1, int(round(rng.normal(mean, max(std, 0.0)))))


def planned_open_days(today: date, n: int) -> int:
    """Planned open days among the n days after today."""
    return sum(not planned_closed(today + timedelta(days=i)) for i in range(1, n + 1))


def is_review_day(product: ProductSpec, day: date, period: Period) -> bool:
    return (day - period.start).days % max(product.review_period_days, 1) == 0


def review_days(products: Iterable[ProductSpec], period: Period) -> list[date]:
    """Every day on which some product is reviewed (where ML forecasts are needed)."""
    periods = {max(p.review_period_days, 1) for p in products}
    return [d for d in period.days() if any((d - period.start).days % r == 0 for r in periods)]


# ---------- strategies ----------


@dataclass
class Review:
    product: ProductSpec
    today: date
    stock: int
    on_order: int
    history: HistoryView


class Strategy:
    name: str = ""

    def __init__(self, params: dict) -> None:
        self.params = dict(params)

    def setup(self, products: Sequence[ProductSpec], before_start: HistoryView, period: Period, config: BacktestConfig) -> None:
        """Called once, at the end of the day before the period starts."""

    def reviews_on(self, product: ProductSpec, day: date, period: Period) -> bool:
        return is_review_day(product, day, period)

    def order_quantity(self, r: Review) -> int:
        raise NotImplementedError


class FixedThreshold(Strategy):
    """(s, Q): when stock + on order <= s, order Q. Checked every day."""

    name = FIXED_THRESHOLD

    def setup(self, products, before_start, period, config) -> None:
        window = config.starting_stock_window_days
        self.s: dict[int, float] = {}
        self.q: dict[int, int] = {}
        for p in products:
            rate = before_start.units(p.product_id, period.start - timedelta(days=window), before_start.today) / window
            self.s[p.product_id] = self.params["s_days"] * rate
            self.q[p.product_id] = int(math.ceil(self.params["q_days"] * rate)) if rate > 0 else 0

    def reviews_on(self, product, day, period) -> bool:
        return True

    def order_quantity(self, r: Review) -> int:
        pid = r.product.product_id
        if self.q[pid] > 0 and r.stock + r.on_order <= self.s[pid]:
            return self.q[pid]
        return 0


class MovingAverageOrderUpTo(Strategy):
    """Phase 5 order-up-to with the 28-open-day moving average (the Phase 5 fallback)."""

    name = MA_ORDER_UP_TO

    def order_quantity(self, r: Review) -> int:
        return self.breakdown(r)["order_quantity"]

    def breakdown(self, r: Review) -> dict:
        p = r.product
        mean, std = decisions.moving_average(r.history.last_open_days(p.product_id, decisions.MA_OPEN_DAYS))
        period = decisions.protection_period(p.planned_lead_time, p.review_period_days)
        return decisions.reorder(
            decisions.ReorderInputs(
                forecast_over_period=mean * planned_open_days(r.today, period),
                sigma=std,
                lead_time_days=p.planned_lead_time,
                review_period_days=p.review_period_days,
                service_level=self.params["service_level"],
                current_stock=r.stock,
                on_order=r.on_order,
                demand_source=decisions.DEMAND_MOVING_AVERAGE,
            )
        )


class MLOrderUpTo(MovingAverageOrderUpTo):
    """Phase 5 order-up-to with the walk-forward Phase 4 model. A product the model
    has no forecast for at a review (too little history) uses the moving average for
    that review; the count is reported."""

    name = ML_ORDER_UP_TO

    def __init__(self, params: dict, forecasts: ForecastProvider) -> None:
        super().__init__(params)
        self.forecasts = forecasts
        self.fallback_reviews = 0
        self.ml_reviews = 0

    def order_quantity(self, r: Review) -> int:
        fs = self.forecasts(r.today)
        p = r.product
        period = decisions.protection_period(p.planned_lead_time, p.review_period_days)
        expected = None
        if fs is not None:
            fs.check(r.today)
            expected = fs.over(p.product_id, r.today, period)
        if expected is None:
            self.fallback_reviews += 1
            return super().order_quantity(r)
        self.ml_reviews += 1
        return decisions.reorder(
            decisions.ReorderInputs(
                forecast_over_period=expected,
                sigma=float(fs.sigma.get(p.product_id, 0.0)),
                lead_time_days=p.planned_lead_time,
                review_period_days=p.review_period_days,
                service_level=self.params["service_level"],
                current_stock=r.stock,
                on_order=r.on_order,
                demand_source=decisions.DEMAND_FORECAST,
            )
        )["order_quantity"]


def make_strategy(name: str, params: dict, forecasts: ForecastProvider | None = None) -> Strategy:
    if name == FIXED_THRESHOLD:
        return FixedThreshold(params)
    if name == MA_ORDER_UP_TO:
        return MovingAverageOrderUpTo(params)
    if name == ML_ORDER_UP_TO:
        if forecasts is None:
            raise ValueError("ML_ORDER_UP_TO needs a forecast provider.")
        return MLOrderUpTo(params, forecasts)
    raise ValueError(f"Unknown strategy {name}")


def grid_for(name: str, config: BacktestConfig) -> list[dict]:
    if name == FIXED_THRESHOLD:
        return [dict(g) for g in config.fixed_grid]
    return [{"service_level": s} for s in config.service_levels]


# ---------- running one strategy ----------


class _Policy:
    """Adapts a strategy to the engine's ordering-policy hook."""

    def __init__(self, strategy: Strategy, products: Sequence[ProductSpec], history: DemandHistory,
                 period: Period, on_order: Mapping[int, int]) -> None:
        self.strategy, self.products, self.history = strategy, products, history
        self.period, self.on_order = period, on_order

    def __call__(self, state: DayState) -> list[OrderRequest]:
        view = self.history.view(state.day)
        orders = []
        for p in self.products:
            if not self.strategy.reviews_on(p, state.day, self.period):
                continue
            q = self.strategy.order_quantity(
                Review(p, state.day, int(state.stock.get(p.product_id, 0)), int(self.on_order[p.product_id]), view)
            )
            if q > 0:
                orders.append(OrderRequest(p.product_id, int(q)))
        return orders


@dataclass
class ProductResult:
    product_id: int
    stock: list[int]  # end-of-day stock, one value per period day
    lost: list[int]  # units of demand lost each day
    ordered: list[int]  # units ordered each day
    starting_stock: int = 0
    units_demanded: int = 0
    units_sold: int = 0
    units_lost: int = 0
    revenue: float = 0.0
    lost_revenue: float = 0.0
    lost_margin: float = 0.0
    holding_cost: float = 0.0
    orders: int = 0
    units_ordered: int = 0
    cycles_with_demand: int = 0
    cycles_without_stockout: int = 0
    unit_cost: float = 0.0
    ordering_cost_each: float = 0.0

    @property
    def stockout_days(self) -> int:
        return sum(1 for x in self.lost if x > 0)

    @property
    def fill_rate(self) -> float | None:
        return self.units_sold / self.units_demanded if self.units_demanded else None

    @property
    def avg_inventory_units(self) -> float:
        return float(np.mean(self.stock)) if self.stock else 0.0

    @property
    def avg_inventory_value(self) -> float:
        return self.avg_inventory_units * self.unit_cost

    @property
    def ordering_cost(self) -> float:
        return self.orders * self.ordering_cost_each

    @property
    def total_cost(self) -> float:
        return self.holding_cost + self.lost_margin + self.ordering_cost

    @property
    def service_level_achieved(self) -> float | None:
        return self.cycles_without_stockout / self.cycles_with_demand if self.cycles_with_demand else None

    def metrics(self) -> dict:
        return {
            "starting_stock": self.starting_stock,
            "units_demanded": self.units_demanded,
            "units_sold": self.units_sold,
            "units_lost": self.units_lost,
            "fill_rate": self.fill_rate,
            "stockout_days": self.stockout_days,
            "revenue": self.revenue,
            "lost_revenue": self.lost_revenue,
            "lost_margin": self.lost_margin,
            "avg_inventory_units": self.avg_inventory_units,
            "avg_inventory_value": self.avg_inventory_value,
            "holding_cost": self.holding_cost,
            "orders": self.orders,
            "units_ordered": self.units_ordered,
            "ordering_cost": self.ordering_cost,
            "total_cost": self.total_cost,
            "cycles_with_demand": self.cycles_with_demand,
            "cycles_without_stockout": self.cycles_without_stockout,
            "service_level_achieved": self.service_level_achieved,
        }


def totals(results: Iterable[ProductResult]) -> dict:
    """Metrics summed over products (rates recomputed from the sums)."""
    rs = list(results)
    s = lambda attr: sum(getattr(r, attr) for r in rs)  # noqa: E731
    demanded, sold = s("units_demanded"), s("units_sold")
    cycles, ok = s("cycles_with_demand"), s("cycles_without_stockout")
    holding, lost_margin, ordering = s("holding_cost"), s("lost_margin"), s("ordering_cost")
    return {
        "products": len(rs),
        "units_demanded": demanded,
        "units_sold": sold,
        "units_lost": s("units_lost"),
        "fill_rate": sold / demanded if demanded else None,
        "stockout_days": s("stockout_days"),
        "revenue": s("revenue"),
        "lost_revenue": s("lost_revenue"),
        "lost_margin": lost_margin,
        "avg_inventory_units": s("avg_inventory_units"),
        "avg_inventory_value": s("avg_inventory_value"),
        "holding_cost": holding,
        "orders": s("orders"),
        "units_ordered": s("units_ordered"),
        "ordering_cost": ordering,
        "total_cost": holding + lost_margin + ordering,
        "service_level_achieved": ok / cycles if cycles else None,
    }


@dataclass
class StrategyResult:
    strategy: str
    params: dict
    period: Period
    products: dict[int, ProductResult]
    notes: dict = field(default_factory=dict)

    @property
    def totals(self) -> dict:
        return totals(self.products.values())


def run_strategy(
    strategy: Strategy,
    products: Sequence[ProductSpec],
    history: DemandHistory,
    period: Period,
    config: BacktestConfig,
) -> StrategyResult:
    """Replay `period` with one strategy, in memory."""
    if period.start - timedelta(days=config.starting_stock_window_days) < history.first_day:
        raise ValueError("The history must cover the starting-stock window before the period.")
    if period.end > history.last_day:
        raise ValueError("The history ends before the period does.")
    days = period.days()
    n = len(days)
    costs = config.costs
    before = history.view(period.start - timedelta(days=1))
    window = config.starting_stock_window_days
    by_id = {p.product_id: p for p in products}
    res: dict[int, ProductResult] = {}
    stock: dict[int, int] = {}
    for p in products:
        units = before.units(p.product_id, period.start - timedelta(days=window), before.today)
        start = starting_stock(units, config.starting_stock_days, window)
        stock[p.product_id] = start
        res[p.product_id] = ProductResult(
            p.product_id, [0] * n, [0] * n, [0] * n, starting_stock=start,
            unit_cost=p.unit_cost, ordering_cost_each=costs.ordering_cost,
        )
    strategy.setup(products, before, period, config)

    on_order: dict[int, int] = defaultdict(int)
    pipeline: dict[date, list[Arrival]] = defaultdict(list)
    order_count: dict[int, int] = defaultdict(int)
    cycle_demand = {pid: defaultdict(int) for pid in by_id}
    cycle_lost = {pid: defaultdict(int) for pid in by_id}
    policy = _Policy(strategy, products, history, period, on_order)
    daily_holding = costs.holding_cost_rate / DAYS_PER_YEAR
    serial = 0

    for i, day in enumerate(days):
        arrivals = pipeline.pop(day, [])
        for a in arrivals:
            on_order[a.product_id] -= a.quantity
        out = simulate_day(day, stock, arrivals, history.lines_on(day), policy)
        stock = out.end_stock
        for s in out.fulfilled:
            r = res[s.product_id]
            r.units_sold += s.quantity
            r.units_demanded += s.quantity
            r.revenue += float(s.unit_price) * s.quantity
            cycle_demand[s.product_id][i // by_id[s.product_id].review_period_days] += s.quantity
        for lost in out.lost:
            r, p = res[lost.product_id], by_id[lost.product_id]
            price = float(lost.unit_price)
            r.units_lost += lost.quantity
            r.units_demanded += lost.quantity
            r.lost[i] += lost.quantity
            r.lost_revenue += price * lost.quantity
            r.lost_margin += max(price - p.unit_cost, 0.0) * lost.quantity
            c = i // p.review_period_days
            cycle_demand[lost.product_id][c] += lost.quantity
            cycle_lost[lost.product_id][c] += lost.quantity
        for req in out.order_requests:
            p = by_id[req.product_id]
            k = order_count[req.product_id]
            order_count[req.product_id] += 1
            lead = draw_lead_time(config.seed, req.product_id, k, p.lead_time_mean, p.lead_time_std)
            serial += 1
            pipeline[day + timedelta(days=lead)].append(Arrival(serial, req.product_id, req.quantity))
            on_order[req.product_id] += req.quantity
            r = res[req.product_id]
            r.orders += 1
            r.units_ordered += req.quantity
            r.ordered[i] += req.quantity
        for pid, r in res.items():
            level = int(stock.get(pid, 0))
            r.stock[i] = level
            r.holding_cost += level * by_id[pid].unit_cost * daily_holding

    for pid, r in res.items():
        cycles = cycle_demand[pid]
        r.cycles_with_demand = sum(1 for v in cycles.values() if v > 0)
        r.cycles_without_stockout = sum(1 for c, v in cycles.items() if v > 0 and cycle_lost[pid][c] == 0)
    notes = {}
    if isinstance(strategy, MLOrderUpTo):
        notes = {"ml_reviews": strategy.ml_reviews, "fallback_reviews": strategy.fallback_reviews}
    return StrategyResult(strategy.name, strategy.params, period, res, notes)


# ---------- tuning and the full backtest ----------


@dataclass
class BacktestOutcome:
    config: BacktestConfig
    tuning: dict[str, dict]  # strategy -> {"chosen": params, "grid": [{params, totals}], "totals": chosen totals}
    test: dict[str, StrategyResult]


ProgressFn = Callable[[str], None]


def tune(name: str, products, history, config: BacktestConfig, forecasts: ForecastProvider | None,
         progress: ProgressFn | None = None) -> dict:
    """Try every setting of the grid on the tuning period; keep the cheapest (the first on a tie)."""
    say = progress or (lambda _m: None)
    grid = []
    best = None
    for params in grid_for(name, config):
        say(f"Tuning {LABELS[name]}: {params}")
        result = run_strategy(make_strategy(name, params, forecasts), products, history, config.tuning, config)
        t = result.totals
        grid.append({"params": params, "totals": t, "notes": result.notes})
        if best is None or t["total_cost"] < best["totals"]["total_cost"] - 1e-9:
            best = grid[-1]
    return {"chosen": best["params"], "totals": best["totals"], "grid": grid,
            "at_grid_edge": at_grid_edge(best["params"], [g["params"] for g in grid])}


def at_grid_edge(chosen: dict, grid: Sequence[dict]) -> bool:
    """True if a chosen value is the largest or smallest the grid tried: the best
    setting may lie outside the grid."""
    for k, v in chosen.items():
        values = [g[k] for g in grid]
        if len(set(values)) > 1 and v in (min(values), max(values)):
            return True
    return False


def steps(config: BacktestConfig) -> int:
    """Strategy replays in a full backtest (for progress reporting)."""
    return sum(len(grid_for(n, config)) for n in STRATEGIES) + len(STRATEGIES)


def run_backtest(
    products: Sequence[ProductSpec],
    history: DemandHistory,
    config: BacktestConfig,
    forecasts: ForecastProvider,
    progress: ProgressFn | None = None,
) -> BacktestOutcome:
    """Tune each strategy on the tuning period, then run it once on the test period."""
    say = progress or (lambda _m: None)
    tuning = {name: tune(name, products, history, config, forecasts, say) for name in STRATEGIES}
    test = {}
    for name in STRATEGIES:
        say(f"Test period: {LABELS[name]} with {tuning[name]['chosen']}")
        test[name] = run_strategy(make_strategy(name, tuning[name]["chosen"], forecasts), products, history,
                                  config.test, config)
    # Every strategy must have faced exactly the same demand.
    for p in products:
        seen = {test[n].products[p.product_id].units_demanded for n in STRATEGIES}
        expected = history.units_demanded(p.product_id, config.test)
        if len(seen) != 1 or abs(seen.pop() - expected) > 1e-6:
            raise RuntimeError(f"Strategies saw different demand for product {p.product_id}.")
    return BacktestOutcome(config=config, tuning=tuning, test=test)


# ---------- comparing and describing ----------


def product_rows(test: Mapping[str, StrategyResult]) -> list[dict]:
    """Per-product comparison. ml_saving_vs_ma > 0: ML cost less than the moving average."""
    rows = []
    for pid in test[ML_ORDER_UP_TO].products:
        m = {n: test[n].products[pid].metrics() for n in STRATEGIES}
        rows.append({
            "product_id": pid,
            "metrics": m,
            "ml_saving_vs_ma": m[MA_ORDER_UP_TO]["total_cost"] - m[ML_ORDER_UP_TO]["total_cost"],
            "ml_saving_vs_fixed": m[FIXED_THRESHOLD]["total_cost"] - m[ML_ORDER_UP_TO]["total_cost"],
        })
    return rows


CURRENCY_SYMBOLS = {"GBP": "£", "INR": "₹", "USD": "$", "EUR": "€"}


def _money(x: float, currency: str = "GBP") -> str:
    """Whole amounts with the currency's symbol, or its code when there is no common symbol."""
    symbol = CURRENCY_SYMBOLS.get(currency)
    return f"{symbol}{x:,.0f}" if symbol else f"{currency} {x:,.0f}"


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _period(p: Period) -> str:
    if p.start.year == p.end.year:
        return f"{p.start.day} {p.start:%b} – {p.end.day} {p.end:%b %Y}"
    return f"{p.start.day} {p.start:%b %Y} – {p.end.day} {p.end:%b %Y}"


def _versus(cost: float, other: float, label: str, currency: str = "GBP") -> str:
    diff = other - cost
    share = f" ({abs(diff) / other * 100:.0f}%)" if other else ""
    if abs(diff) < 0.5:
        return f"the same as {label}"
    word = "less" if diff > 0 else "more"
    return f"{_money(abs(diff), currency)}{share} {word} than {label} ({_money(other, currency)})"


def summary_text(
    test: Mapping[str, Mapping], tuning_period: Period, test_period: Period, n_products: int,
    rows: Sequence[dict] = (), names: Mapping[int, str] | None = None, currency: str = "GBP",
) -> str:
    """A plain-language summary built only from the computed numbers, in the given currency."""
    names = names or {}
    money = lambda x: _money(x, currency)  # noqa: E731
    order = sorted(STRATEGIES, key=lambda n: test[n]["total_cost"])
    best, others = order[0], order[1:]
    b = test[best]
    parts = [
        f"Over the test period ({_period(test_period)}, {n_products} products), each strategy used the setting "
        f"that cost least on the tuning period ({_period(tuning_period)}).",
        f"{LABELS[best]} had the lowest total inventory cost: {money(b['total_cost'])}, "
        + " and ".join(_versus(b["total_cost"], test[o]["total_cost"], IN_TEXT[o], currency) for o in others) + ".",
        f"That cost is {money(b['holding_cost'])} holding, {money(b['lost_margin'])} lost margin and "
        f"{money(b['ordering_cost'])} ordering ({b['orders']:,} orders).",
        "Fill rate, stockout days and average stock held at cost: "
        + "; ".join(
            f"{IN_TEXT[n]} {_pct(test[n]['fill_rate'])}, {test[n]['stockout_days']:,} days, "
            f"{money(test[n]['avg_inventory_value'])}"
            for n in STRATEGIES
        ) + ".",
    ]
    if rows:
        better = sum(1 for r in rows if r["ml_saving_vs_ma"] > 0.5)
        top = max(rows, key=lambda r: r["ml_saving_vs_ma"])
        low = min(rows, key=lambda r: r["ml_saving_vs_ma"])
        name = lambda r: names.get(r["product_id"], f"product {r['product_id']}")  # noqa: E731
        sentence = f"ML cost less than the moving average on {better} of {len(rows)} products"
        if top["ml_saving_vs_ma"] > 0.5:
            sentence += f"; it helped most on {name(top)} ({money(top['ml_saving_vs_ma'])} less)"
        if low["ml_saving_vs_ma"] < -0.5:
            sentence += f" and did worst on {name(low)} ({money(-low['ml_saving_vs_ma'])} more)"
        parts.append(sentence + ".")
    return " ".join(parts)
