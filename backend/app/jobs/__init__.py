"""Background jobs: registry (job types), runner (APScheduler) and the job types.

register_all() imports every module that registers job types. Call it once at
startup (main.py does); later phases add their modules to it.
"""


def register_all() -> None:
    from app.jobs import (  # noqa: F401
        analytics_jobs,
        backtest_jobs,
        decision_jobs,
        forecast_jobs,
        live_jobs,
        onboarding_jobs,
        simulation_jobs,
        workspace_jobs,
    )
