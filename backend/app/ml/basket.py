"""Market basket analysis: association rules between products bought together.

Baskets are invoices from the demand history (services.demand_source) up to the
end of the cutoff date (today when the job ran). In simulation that is
historical_sales, customer demand from the dataset, so a product we were out of
stock of still shows what customers wanted; in live mode, the business's own sales.
Nothing after the cutoff is read: load_invoice_lines() bounds the query.

Steps:
  1. load_invoice_lines(): (invoice_no, product_id) pairs in the lookback window.
  2. build_baskets(): one row per invoice, one boolean column per product that
     appears in at least min_product_invoices invoices. Invoices whose products are
     all filtered out stay as empty rows, so support is always a share of all
     invoices in the window.
  3. mine_rules(): FP-Growth (mlxtend) for frequent itemsets, then association
     rules filtered by confidence and lift, strongest (by lift) first.

build_baskets() and mine_rules() are pure (no database) and tested on their own.
"""

from dataclasses import asdict, dataclass
from datetime import date, timedelta
import math

import pandas as pd
from mlxtend.frequent_patterns import association_rules, fpgrowth
from sqlalchemy.orm import Session

from app.services import clock_service, demand_source

RULE_COLUMNS = [
    "antecedents",
    "consequents",
    "size",
    "support",
    "confidence",
    "lift",
    "leverage",
    "conviction",
    "antecedent_support",
    "consequent_support",
]


@dataclass(frozen=True)
class BasketParams:
    lookback_days: int = 365
    min_product_invoices: int = 30
    min_support: float = 0.01
    min_confidence: float = 0.2
    min_lift: float = 1.2
    max_len: int = 3
    max_rules: int = 2000

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Baskets:
    onehot: pd.DataFrame  # index: invoice_no; columns: product ids; bool
    n_baskets: int
    n_lines: int
    n_products_seen: int

    @property
    def n_products(self) -> int:
        return self.onehot.shape[1]


def window(cutoff: date, lookback_days: int) -> tuple[date, date]:
    """First and last day of the baskets used for a cutoff date (both inclusive)."""
    return cutoff - timedelta(days=lookback_days - 1), cutoff


def load_invoice_lines(db: Session, cutoff: date, lookback_days: int) -> pd.DataFrame:
    """Distinct (invoice_no, product_id) pairs sold in the lookback window ending
    at the end of `cutoff`. Rows after the cutoff are never read."""
    first, last = window(cutoff, lookback_days)
    rows = db.execute(
        demand_source.sql(
            db,
            """
            SELECT DISTINCT invoice_no, product_id
            FROM {demand} d
            WHERE sold_at >= :t0 AND sold_at < :t1 AND invoice_no IS NOT NULL
            """,
        ),
        {
            "t0": clock_service.day_start(first),
            "t1": clock_service.day_start(last + timedelta(days=1)),
        },
    ).all()
    return pd.DataFrame(rows, columns=["invoice_no", "product_id"])


def build_baskets(lines: pd.DataFrame, min_product_invoices: int) -> Baskets:
    lines = lines[["invoice_no", "product_id"]].drop_duplicates()
    invoices = pd.Index(sorted(lines["invoice_no"].unique()), name="invoice_no")
    counts = lines.groupby("product_id")["invoice_no"].nunique()
    keep = counts[counts >= min_product_invoices].index
    kept = lines[lines["product_id"].isin(keep)]
    if kept.empty:
        onehot = pd.DataFrame(index=invoices)
    else:
        onehot = (
            pd.crosstab(kept["invoice_no"], kept["product_id"])
            .gt(0)
            .reindex(index=invoices, fill_value=False)
        )
        onehot = onehot.reindex(columns=sorted(onehot.columns))
        onehot.columns = [int(c) for c in onehot.columns]
    return Baskets(
        onehot=onehot.astype(bool),
        n_baskets=len(invoices),
        n_lines=len(lines),
        n_products_seen=int(counts.size),
    )


def _ids(items: frozenset) -> tuple[int, ...]:
    return tuple(sorted(int(i) for i in items))


def mine_rules(baskets: Baskets, params: BasketParams) -> pd.DataFrame:
    """Association rules, strongest first. Product ids in antecedents/consequents
    are sorted tuples. Columns: RULE_COLUMNS."""
    empty = pd.DataFrame(columns=RULE_COLUMNS)
    if baskets.n_baskets == 0 or baskets.n_products < 2:
        return empty
    frequent = fpgrowth(
        baskets.onehot, min_support=params.min_support, use_colnames=True, max_len=params.max_len
    )
    if frequent.empty or frequent["itemsets"].map(len).max() < 2:
        return empty
    rules = association_rules(
        frequent,
        num_itemsets=baskets.n_baskets,
        metric="confidence",
        min_threshold=params.min_confidence,
    )
    rules = rules[rules["lift"] >= params.min_lift]
    if rules.empty:
        return empty

    out = pd.DataFrame(
        {
            "antecedents": rules["antecedents"].map(_ids),
            "consequents": rules["consequents"].map(_ids),
            "support": rules["support"].astype(float),
            "confidence": rules["confidence"].astype(float),
            "lift": rules["lift"].astype(float),
            "leverage": rules["leverage"].astype(float),
            "conviction": rules["conviction"].map(
                lambda v: None if v is None or not math.isfinite(v) else float(v)
            ),
            "antecedent_support": rules["antecedent support"].astype(float),
            "consequent_support": rules["consequent support"].astype(float),
        }
    )
    out["size"] = out["antecedents"].map(len) + out["consequents"].map(len)
    out = out.sort_values(
        ["lift", "confidence", "support", "antecedents", "consequents"],
        ascending=[False, False, False, True, True],
        kind="mergesort",
    ).head(params.max_rules)
    return out[RULE_COLUMNS].reset_index(drop=True)
