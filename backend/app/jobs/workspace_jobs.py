"""Background job type for the workspace: reloading the simulation dataset after a
full reset (services.workspace_service)."""

from app.core.config import settings
from app.jobs.registry import JobContext, register_job_type
from app.services import clock_service, decision_service, forecast_service, workspace_service


@register_job_type(
    workspace_service.RELOAD_JOB,
    uses_clock_lock=True,
    description="After a full reset: load the simulation dataset again and start its timeline.",
)
def run_reload(ctx: JobContext) -> dict:
    ctx.progress(0, 1, "Loading the simulation dataset (about a minute)")
    result = workspace_service.reload_dataset(ctx.db, ctx.params["start_date"])
    ctx.progress(1, 1, "Done")
    # The seed recreated the clock row, which freed the clock lock: claim it again so
    # it passes along the chain like after any new timeline.
    ctx.db.rollback()
    if clock_service.try_claim_lock(ctx.db):
        ctx.db.commit()
        if settings.FORECAST_AFTER_CLOCK_JOBS and forecast_service.has_forecast_products(ctx.db):
            ctx.chain(forecast_service.GENERATE_JOB)
        elif settings.DECISIONS_AFTER_CLOCK_JOBS:
            ctx.chain(decision_service.DECISIONS_JOB)
    return result
