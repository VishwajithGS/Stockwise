"""Business settings and the dataset cleaning report."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import business
from app.core.config import settings
from app.core.errors import NotFoundError
from app.data.synthetic import HOLDING_COST_RATE
from app.models.app_settings import AppSettings
from app.models.data_import_run import DataImportRun
from app.schemas.settings import CleaningReportRead, SettingsRead


def get_settings(db: Session) -> SettingsRead:
    row = db.get(AppSettings, 1)
    return SettingsRead(
        holding_cost_rate=row.holding_cost_rate if row else Decimal(HOLDING_COST_RATE),
        holding_cost_is_synthetic=row.holding_cost_is_synthetic if row else True,
        ordering_cost=row.ordering_cost if row else Decimal("20.00"),
        ordering_cost_is_synthetic=row.ordering_cost_is_synthetic if row else True,
        currency=business.currency(),
        starting_stock_days=settings.STARTING_STOCK_DAYS,
        starting_stock_window_days=settings.STARTING_STOCK_WINDOW_DAYS,
        synthetic_seed=settings.SYNTHETIC_SEED,
        default_start_date=settings.SIM_START_DATE,
    )


def latest_cleaning_report(db: Session) -> CleaningReportRead:
    run = db.scalar(
        select(DataImportRun)
        .where(DataImportRun.kind == "dataset_seed")
        .order_by(DataImportRun.id.desc())
        .limit(1)
    )
    if run is None:
        raise NotFoundError(
            "No cleaning report yet. Run `python -m app.data.prepare` and `python -m app.data.seed`.",
            code="no_report",
        )
    report = run.report or {}
    return CleaningReportRead(
        id=run.id,
        created_at=run.created_at,
        source_file=run.source_file,
        cleaning=report.get("cleaning", {}),
        synthetic=report.get("synthetic"),
        seed=report.get("seed"),
    )
