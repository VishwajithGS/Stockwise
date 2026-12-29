from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class OnboardingUpload(Base):
    """A sales-history file waiting for (or processed by) its import job.

    Suppliers and products are imported inside the request; a sales history can
    hold up to 500,000 lines, so its confirmed file is stored here and imported by
    the `onboarding.import_sales` job. The file itself is deleted once the job has
    finished (success or failure); the report stays. Timestamps are wall-clock.
    """

    __tablename__ = "onboarding_uploads"
    __table_args__ = (
        CheckConstraint("kind IN ('suppliers', 'products', 'sales')", name="kind_valid"),
        CheckConstraint("status IN ('PENDING', 'IMPORTED', 'FAILED')", name="status_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(255))
    content: Mapped[bytes | None] = mapped_column(LargeBinary)
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING", server_default="PENDING")
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job_runs.id", ondelete="SET NULL"))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
