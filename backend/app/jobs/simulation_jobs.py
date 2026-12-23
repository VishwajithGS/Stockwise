"""Background job types for the simulation clock. Both hold the clock lock."""

from datetime import date

from app.jobs.registry import JobContext, register_job_type
from app.services import simulation_service


@register_job_type(
    simulation_service.START_DATE_JOB,
    uses_clock_lock=True,
    description="Start a new timeline at a date and replay that day.",
)
def run_set_start_date(ctx: JobContext) -> dict:
    start = date.fromisoformat(ctx.params["start_date"])
    ctx.progress(0, 1, f"Starting a new timeline at {start.isoformat()}")
    result = simulation_service.reset_timeline(ctx.db, start)
    ctx.progress(1, 1, "Done")
    return simulation_service.reset_summary(result)


@register_job_type(
    simulation_service.ADVANCE_JOB,
    uses_clock_lock=True,
    description="Replay the next 1, 7 or 30 days.",
)
def run_advance(ctx: JobContext) -> dict:
    return simulation_service.advance_days(ctx.db, int(ctx.params["days"]), ctx.progress)
