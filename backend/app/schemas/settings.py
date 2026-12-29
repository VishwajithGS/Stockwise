from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel


class SettingsRead(BaseModel):
    holding_cost_rate: Decimal
    holding_cost_is_synthetic: bool
    ordering_cost: Decimal
    ordering_cost_is_synthetic: bool
    currency: str
    starting_stock_days: int
    starting_stock_window_days: int
    synthetic_seed: int
    default_start_date: date


class CleaningReportRead(BaseModel):
    id: int
    created_at: datetime
    source_file: str | None
    cleaning: dict[str, Any]
    synthetic: dict[str, Any] | None
    seed: dict[str, Any] | None
