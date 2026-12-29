"""Background job for the decision engines (Phase 5). Holds the clock lock, so the
recommendations are computed for exactly the day the clock stopped on."""

from app.jobs.registry import JobContext, register_job_type
from app.services import decision_service


@register_job_type(
    decision_service.DECISIONS_JOB,
    uses_clock_lock=True,
    description="Recompute reorder, stockout-risk and dead-stock recommendations and alerts as of today.",
)
def run_decisions(ctx: JobContext) -> dict:
    return decision_service.generate(ctx.db, ctx.job_id, ctx.progress)
