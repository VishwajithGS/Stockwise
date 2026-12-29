from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.job import JobRead


class BusinessSettings(BaseModel):
    """A live business's settings, entered when live setup starts (editable later)."""

    model_config = ConfigDict(extra="forbid")

    currency: str = Field("INR", pattern=r"^[A-Z]{3}$", description="ISO 4217 code, e.g. INR, GBP, USD.")
    timezone: str = Field("Asia/Kolkata", min_length=1, max_length=64, description="IANA time zone.")
    closed_weekdays: list[int] = Field(
        default_factory=list, description="Weekdays the shop is closed: 0 = Monday ... 6 = Sunday."
    )
    holiday_country: str = Field("IN", min_length=2, max_length=8,
                                 description="Country whose public holidays are calendar features.")
    holding_cost_rate: Decimal = Field(Decimal("0.20"), ge=0, le=1, description="Yearly, as a fraction of unit cost.")
    ordering_cost: Decimal = Field(Decimal("20.00"), ge=0, max_digits=12, decimal_places=2,
                                   description="Fixed cost of placing one product order, in the business's currency.")

    @field_validator("closed_weekdays")
    @classmethod
    def _weekdays(cls, v: list[int]) -> list[int]:
        days = sorted(set(v))
        if any(d < 0 or d > 6 for d in days):
            raise ValueError("Weekdays are 0 (Monday) to 6 (Sunday).")
        if len(days) == 7:
            raise ValueError("The shop must be open on at least one weekday.")
        return days


class BusinessSettingsRead(BusinessSettings):
    model_config = ConfigDict(extra="ignore")


class LiveSetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: str = Field(description='Type "LIVE" to confirm. All simulation business data is deleted.')
    settings: BusinessSettings = Field(default_factory=BusinessSettings)
    deactivate_demo_users: bool = Field(
        True, description="Deactivate the demo accounts (…@stockwise.example.com), whose password is public. "
        "Your own account is never deactivated."
    )


class ResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: str = Field(description='Type "RESET" to confirm. All business data is deleted; users are kept.')
    reload_dataset: bool = Field(True, description="Reload the simulation dataset afterwards, when its files are present.")


class WorkspaceCounts(BaseModel):
    suppliers: int
    products: int
    forecast_products: int
    sales: int
    history_first_day: date | None
    history_last_day: date | None


class WorkspaceRead(BaseModel):
    mode: Literal["SIMULATION", "LIVE"]
    setup_complete: bool
    live_since: date | None
    today: date
    currency: str
    timezone: str
    settings: BusinessSettingsRead
    counts: WorkspaceCounts
    dataset_available: bool = Field(description="Whether the dataset files needed to reload the simulation exist.")
    demo_users_active: int = Field(description="Active demo accounts (…@stockwise.example.com).")
    confirm_live: str = "LIVE"
    confirm_reset: str = "RESET"


class WorkspaceAction(BaseModel):
    workspace: WorkspaceRead
    job: JobRead | None = None
    message: str


class WorkspaceOptions(BaseModel):
    timezones: list[str]
    holiday_countries: list[str]
    common_currencies: list[str]
