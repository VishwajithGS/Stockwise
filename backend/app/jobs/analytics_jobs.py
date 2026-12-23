"""Background job types for analytics (Phase 3)."""

from app.jobs.registry import JobContext, register_job_type
from app.ml.basket import BasketParams
from app.services import basket_service


@register_job_type(
    basket_service.BASKET_JOB,
    # Holds the clock lock so the cutoff (simulated today) can't move mid-run and
    # only one run happens at a time.
    uses_clock_lock=True,
    description="Market basket analysis: association rules from invoices up to today.",
)
def run_market_basket(ctx: JobContext) -> dict:
    params = BasketParams(**ctx.params)
    return basket_service.run(ctx.db, ctx.job_id, params, ctx.progress)
