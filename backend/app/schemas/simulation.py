from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.job import JobRead


class ClockRead(BaseModel):
    mode: Literal["SIMULATION", "LIVE"] = Field(
        description="SIMULATION replays the dataset; LIVE runs on the business's own data with the real date."
    )
    setup_complete: bool = Field(description="LIVE only: false during live setup, true after Go live.")
    live_since: date | None = Field(description="LIVE only: the real date live setup started.")
    currency: str = Field(description="Currency of every money value (GBP in simulation).")
    timezone: str = Field(description="Time zone of business days (UTC in simulation).")
    today: date = Field(
        description="Business today: the simulated date (day `today` has been fully replayed), "
        "or the real date in the business's time zone when live."
    )
    start_date: date | None
    is_default: bool = Field(description="True when no simulation date has been set yet.")
    is_running: bool = Field(description="True while the clock is being advanced or reset.")
    active_job: JobRead | None = Field(description="The clock job in progress, if any.")
    last_job: JobRead | None = Field(description="The most recent clock job someone started, finished or not.")
    followup_job: JobRead | None = Field(
        description="The last job of the chain queued automatically after last_job "
        "(forecast update, then recommendations), if any."
    )
    followup_jobs: list[JobRead] = Field(
        default_factory=list,
        description="Every job of that chain, in order.",
    )
    data_first_day: date | None
    data_last_day: date | None
    earliest_start: date | None
    latest_start: date | None
    days_remaining: int | None = Field(description="Days left before the end of the data.")
    default_start_date: date


class StartDateRequest(BaseModel):
    start_date: date
    confirm: bool = Field(
        description="Must be true: this deletes every sale, lost sale, purchase order and "
        "stock movement of the current timeline."
    )


class AdvanceRequest(BaseModel):
    days: Literal[1, 7, 30]
