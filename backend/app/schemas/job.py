from datetime import datetime
from typing import Any

from pydantic import computed_field

from app.models.enums import JobStatus
from app.schemas.common import ORMModel


class JobRead(ORMModel):
    id: int
    type: str
    status: JobStatus
    progress: int
    total: int | None
    message: str | None
    params: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    created_by: int | None
    parent_job_id: int | None = None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @computed_field
    @property
    def percent(self) -> int | None:
        if not self.total:
            return 100 if self.status == JobStatus.SUCCEEDED else None
        return min(100, round(100 * self.progress / self.total))

    @computed_field
    @property
    def is_finished(self) -> bool:
        return self.status in (JobStatus.SUCCEEDED, JobStatus.FAILED)
