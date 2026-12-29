"""Background job type for strategy backtesting (Phase 6)."""

from app.jobs.registry import JobContext, register_job_type
from app.services import backtest_service


@register_job_type(
    backtest_service.BACKTEST_JOB,
    # Backtests read only the dataset and settings and never touch the live timeline,
    # so they don't hold the clock lock (a full run can take half an hour). One runs
    # at a time (checked when it is queued).
    uses_clock_lock=False,
    description="Strategy backtest: tune three ordering strategies on one period and compare them on another.",
)
def run_backtest(ctx: JobContext) -> dict:
    return backtest_service.run(ctx.db, ctx.job_id, int(ctx.params["run_id"]), ctx.progress)
