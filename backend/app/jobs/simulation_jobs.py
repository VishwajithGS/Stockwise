"""Background job types for the simulation clock. Both hold the clock lock."""

from datetime import date

from app.core.config import settings
from app.jobs.registry import JobContext, register_job_type
from app.services import decision_service, forecast_service, simulation_service


def _chain_forecasts(ctx: JobContext) -> None:
    """After the clock moves: regenerate forecasts (retraining weekly), which then
    chain the decisions; with forecasting off, go straight to the decisions. The
    clock lock passes along the chain."""
    if settings.FORECAST_AFTER_CLOCK_JOBS and forecast_service.has_forecast_products(ctx.db):
        ctx.chain(forecast_service.GENERATE_JOB)
    elif settings.DECISIONS_AFTER_CLOCK_JOBS:
        ctx.chain(decision_service.DECISIONS_JOB)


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
    _chain_forecasts(ctx)
    return simulation_service.reset_summary(result)


@register_job_type(
    simulation_service.ADVANCE_JOB,
    uses_clock_lock=True,
    description="Replay the next 1, 7 or 30 days.",
)
def run_advance(ctx: JobContext) -> dict:
    result = simulation_service.advance_days(ctx.db, int(ctx.params["days"]), ctx.progress)
    _chain_forecasts(ctx)
    return result
