"""Background job types for demand forecasting. Both hold the clock lock, so the
simulated "today" a model is trained on and forecasts from can't move mid-run."""

from app.core.config import settings
from app.jobs.registry import JobContext, register_job_type
from app.services import decision_service, forecast_service


def _chain_decisions(ctx: JobContext) -> None:
    """Recommendations depend on the forecasts, so they are refreshed next."""
    if settings.DECISIONS_AFTER_CLOCK_JOBS:
        ctx.chain(decision_service.DECISIONS_JOB)


@register_job_type(
    forecast_service.GENERATE_JOB,
    uses_clock_lock=True,
    description="Forecast the next 30 days as of today; retrain first when the model is a week old.",
)
def run_generate(ctx: JobContext) -> dict:
    result = forecast_service.generate(ctx.db, ctx.job_id, ctx.progress)
    _chain_decisions(ctx)
    return result


@register_job_type(
    forecast_service.TRAIN_JOB,
    uses_clock_lock=True,
    description="Retrain the forecasting model on demand up to today, then forecast.",
)
def run_train(ctx: JobContext) -> dict:
    result = forecast_service.generate(ctx.db, ctx.job_id, ctx.progress, force_train=True)
    _chain_decisions(ctx)
    return result
