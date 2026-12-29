import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core import db as core_db
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.jobs import register_all, runner
from app.services import job_service, live_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("stockwise")

register_all()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Jobs left running by a previous server can never finish: mark them failed
    # and free the clock lock before accepting new work.
    try:
        with core_db.SessionLocal() as db:
            job_service.recover_interrupted(db)
    except Exception:  # noqa: BLE001 - the API should still start (e.g. before migrations)
        logger.exception("Could not check for interrupted jobs")
    runner.start_scheduler()
    # Live mode: check every few minutes whether tonight's refresh is due (and once
    # right away, so a night missed while the server was down runs now).
    runner.schedule_interval(live_service.tick, settings.LIVE_TICK_MINUTES, "live-nightly-tick")
    yield
    runner.shutdown_scheduler()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Predictive inventory decisions for small and medium retailers. "
        f"Money values are in {settings.CURRENCY} in simulation mode and in the business's "
        "own currency in live mode; every money response names its currency.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(api_router)
    return app


app = create_app()
