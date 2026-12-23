"""Market basket analysis requests and responses."""

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.ml.basket import BasketParams
from app.schemas.job import JobRead

_D = BasketParams()


class BasketRunRequest(BaseModel):
    """Thresholds for one run; anything left out uses the default."""

    model_config = ConfigDict(extra="forbid")

    lookback_days: int = Field(_D.lookback_days, ge=30, le=740)
    min_product_invoices: int = Field(_D.min_product_invoices, ge=1, le=5000)
    min_support: float = Field(_D.min_support, ge=0.002, le=0.5)
    min_confidence: float = Field(_D.min_confidence, ge=0.01, le=1)
    min_lift: float = Field(_D.min_lift, ge=1, le=100)
    max_len: int = Field(_D.max_len, ge=2, le=4)
    max_rules: int = Field(_D.max_rules, ge=10, le=10_000)

    def to_params(self) -> BasketParams:
        return BasketParams(**self.model_dump())


class RuleProduct(BaseModel):
    id: int
    sku: str
    name: str
    is_active: bool


class RuleRead(BaseModel):
    id: int
    antecedents: list[RuleProduct] = Field(description="If a basket has these products ...")
    consequents: list[RuleProduct] = Field(description="... it often also has these.")
    size: int
    support: float = Field(description="Share of all baskets containing every product of the rule.")
    confidence: float = Field(description="Share of baskets with the antecedents that also have the consequents.")
    lift: float = Field(description="Confidence / consequent support; above 1 = bought together more than by chance.")
    leverage: float
    conviction: float | None
    antecedent_support: float
    consequent_support: float


class RulesPage(BaseModel):
    items: list[RuleRead]
    total: int
    page: int
    page_size: int
    job_id: int | None
    computed_for: date | None


class FrequentlyBoughtWith(BaseModel):
    product_id: int
    computed_for: date | None
    items: list[RuleRead]


class BasketStatus(BaseModel):
    today: date
    latest_run: JobRead | None = Field(description="The run whose rules are served.")
    computed_for: date | None
    is_stale: bool = Field(description="True when the rules were computed for a date before today.")
    summary: dict[str, Any] | None
    active_job: JobRead | None
    last_job: JobRead | None
    defaults: dict[str, Any]
