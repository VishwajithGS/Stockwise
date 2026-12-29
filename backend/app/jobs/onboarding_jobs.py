"""Background job type for onboarding (live mode part 2): writing a confirmed sales history."""

from app.jobs.registry import JobContext, register_job_type
from app.services import onboarding_service


@register_job_type(
    onboarding_service.SALES_JOB,
    # It writes sales and rebuilds the trading calendar, which the nightly refresh
    # and forecasts read: hold the clock lock so they never see half an import.
    uses_clock_lock=True,
    description="Import a sales history file (all lines or none).",
)
def import_sales(ctx: JobContext) -> dict:
    return onboarding_service.run_sales_import(ctx.db, int(ctx.params["upload_id"]), ctx.progress)
