from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.job import JobRead


class ClockRead(BaseModel):
    today: date = Field(description="The simulated today. Day `today` has been fully replayed.")
    start_date: date | None
    is_default: bool = Field(description="True when no simulation date has been set yet.")
    is_running: bool = Field(description="True while the clock is being advanced or reset.")
    active_job: JobRead | None = Field(description="The clock job in progress, if any.")
    last_job: JobRead | None = Field(description="The most recent clock job, finished or not.")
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
