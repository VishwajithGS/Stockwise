"""Background job type for live mode: the nightly refresh (services.live_service)."""

from app.jobs.registry import JobContext, register_job_type
from app.services import live_service


@register_job_type(
    live_service.NIGHTLY_JOB,
    uses_clock_lock=True,
    description="Live mode, every night: record yesterday's closing stock and calendar, "
    "then refresh forecasts (retraining weekly), recommendations and alerts.",
)
def run_nightly(ctx: JobContext) -> dict:
    ctx.progress(0, 1, "Recording closing stock and the trading calendar")
    summary, next_job = live_service.nightly(ctx.db)
    ctx.progress(1, 1, "Done")
    if next_job:
        ctx.chain(next_job)
    return summary
