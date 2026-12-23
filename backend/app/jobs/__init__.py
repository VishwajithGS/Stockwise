"""Background jobs: registry (job types), runner (APScheduler) and the job types.

register_all() imports every module that registers job types. Call it once at
startup (main.py does); later phases add their modules to it.
"""


def register_all() -> None:
    from app.jobs import analytics_jobs, simulation_jobs  # noqa: F401
