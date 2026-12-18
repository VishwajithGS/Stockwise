"""Synthetic values the dataset does not contain: suppliers, lead times and unit costs.

Everything here is generated from one fixed random seed, so a re-seed produces
exactly the same values. Every value is documented in ASSUMPTIONS.md and marked
in the database (Supplier.is_synthetic, Product.is_synthetic_cost,
AppSettings.holding_cost_is_synthetic).
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

from app.data.categories import CATEGORY_NAMES, OTHER

MARGIN_FACTOR_RANGE = (0.55, 0.70)  # unit_cost = unit_price x factor (per category)
LEAD_TIME_MEAN_RANGE = (2, 10)  # days, inclusive
LEAD_TIME_STD_FRACTION_RANGE = (0.10, 0.30)  # std = mean x fraction
HOLDING_COST_RATE = Decimal("0.20")  # 20% of unit cost per year

# Five fictional suppliers; each category is bought from one of them.
SUPPLIER_PLAN: list[tuple[str, list[str]]] = [
    ("Supplier A - Seasonal & Party (synthetic)", ["Christmas", "Party & Gifts"]),
    ("Supplier B - Kitchen & Storage (synthetic)", ["Kitchen & Dining", "Storage"]),
    ("Supplier C - Home & Lighting (synthetic)", ["Home Decor", "Candles & Lighting"]),
    ("Supplier D - Bags & Accessories (synthetic)",
     ["Bags", "Jewellery & Accessories", "Stationery & Cards"]),
    ("Supplier E - Toys, Garden & General (synthetic)",
     ["Toys, Games & Crafts", "Garden & Outdoor", OTHER]),
]


@dataclass(frozen=True)
class SyntheticSupplier:
    code: str
    name: str
    categories: list[str]
    avg_lead_time_days: float
    lead_time_std_days: float


@dataclass(frozen=True)
class SyntheticPlan:
    seed: int
    margin_factors: dict[str, float]  # category -> factor
    suppliers: list[SyntheticSupplier]

    def supplier_for(self, category: str) -> SyntheticSupplier:
        for s in self.suppliers:
            if category in s.categories:
                return s
        raise KeyError(category)

    def as_report(self) -> dict:
        return {
            "seed": self.seed,
            "margin_factor_range": list(MARGIN_FACTOR_RANGE),
            "margin_factors": self.margin_factors,
            "lead_time_mean_range_days": list(LEAD_TIME_MEAN_RANGE),
            "lead_time_std_fraction_range": list(LEAD_TIME_STD_FRACTION_RANGE),
            "suppliers": [
                {
                    "name": s.name,
                    "categories": s.categories,
                    "avg_lead_time_days": s.avg_lead_time_days,
                    "lead_time_std_days": s.lead_time_std_days,
                }
                for s in self.suppliers
            ],
            "holding_cost_rate": str(HOLDING_COST_RATE),
        }


def make_plan(seed: int) -> SyntheticPlan:
    """Draw every synthetic value in a fixed order from one seeded generator."""
    rng = np.random.default_rng(seed)
    margin_factors = {
        name: round(float(rng.uniform(*MARGIN_FACTOR_RANGE)), 2) for name in CATEGORY_NAMES
    }
    suppliers = []
    for i, (name, categories) in enumerate(SUPPLIER_PLAN):
        mean = int(rng.integers(LEAD_TIME_MEAN_RANGE[0], LEAD_TIME_MEAN_RANGE[1] + 1))
        std = round(mean * float(rng.uniform(*LEAD_TIME_STD_FRACTION_RANGE)), 1)
        suppliers.append(
            SyntheticSupplier(
                code=chr(ord("A") + i),
                name=name,
                categories=categories,
                avg_lead_time_days=float(mean),
                lead_time_std_days=std,
            )
        )
    covered = {c for s in suppliers for c in s.categories}
    missing = set(CATEGORY_NAMES) - covered
    if missing:
        raise ValueError(f"Categories without a supplier: {sorted(missing)}")
    return SyntheticPlan(seed=seed, margin_factors=margin_factors, suppliers=suppliers)


def to_money(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def unit_cost(unit_price: Decimal, factor: float) -> Decimal:
    """unit_price x factor, rounded to pence, at least GBP 0.01."""
    cost = (unit_price * Decimal(str(factor))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return max(cost, Decimal("0.01"))
