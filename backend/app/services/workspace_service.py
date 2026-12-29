"""The workspace: which data StockWise runs on, and switching it.

  SIMULATION --start_live_setup()--> LIVE (setup) --go_live()--> LIVE (running)
       ^                                                             |
       +--------------------------- full_reset() <-------------------+

start_live_setup (OWNER, typed "LIVE"): deletes all business data (products,
    suppliers, categories, sales, dataset history, stock ledger, purchase orders,
    forecasts, recommendations, alerts, backtests, jobs), keeps users, stores the
    business settings and switches to LIVE with setup_complete = false. One-way.
go_live (OWNER): needs at least one product; chooses the forecast products, sets
    setup_complete and queues the first nightly refresh right away.
full_reset (OWNER, typed "RESET"): deletes all business data again, keeps users,
    returns to SIMULATION at the default start date and, when the dataset files
    exist, reloads the dataset in a background job (without demo accounts).

Every switch holds the clock lock and refuses while any job is pending or running,
so nothing reads or writes business data while it is deleted.
"""

import logging
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import BadRequestError, ConflictError
from app.data.config import CLEAN_PARQUET, PRODUCTS_PARQUET, REPORT_JSON
from app.data.synthetic import HOLDING_COST_RATE
from app.ml import calendar
from app.models import Base
from app.models.app_settings import AppSettings
from app.models.enums import ClockMode
from app.models.job_run import JobRun
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.workspace import BusinessSettings
from app.services import business_service, clock_service, forecast_service, job_service

logger = logging.getLogger("stockwise.workspace")

CONFIRM_LIVE = "LIVE"
CONFIRM_RESET = "RESET"
RELOAD_JOB = "workspace.reload_dataset"
DEMO_EMAIL_DOMAIN = "@stockwise.example.com"
KEPT_TABLES = {"users", "app_settings", "simulation_state"}
COMMON_CURRENCIES = ["INR", "GBP", "USD", "EUR", "AED", "SGD", "AUD", "CAD", "JPY", "LKR", "NPR", "BDT"]


def cleared_tables() -> list[str]:
    """Every business table: everything except users, settings and the clock row.
    Taken from the models, so a table added later is cleared too."""
    return sorted(set(Base.metadata.tables) - KEPT_TABLES)


def dataset_available() -> bool:
    return all(p.exists() for p in (CLEAN_PARQUET, PRODUCTS_PARQUET, REPORT_JSON))


# ---------- reading ----------


def _settings_row(db: Session) -> AppSettings:
    row = db.get(AppSettings, 1)
    if row is None:
        row = AppSettings(id=1, holding_cost_rate=HOLDING_COST_RATE)
        db.add(row)
        db.flush()
    return row


def status(db: Session) -> dict:
    state = clock_service.ensure_state(db)
    s = _settings_row(db)
    ctx = business_service.load(db)
    first, last = db.execute(text(
        "SELECT (min(sold_at) AT TIME ZONE :tz)::date, (max(sold_at) AT TIME ZONE :tz)::date FROM sales"
    ), {"tz": ctx.tz_name}).one()
    return {
        "mode": state.mode.value,
        "setup_complete": state.setup_complete,
        "live_since": state.live_since,
        "today": clock_service.get_today(db),
        "currency": ctx.currency,
        "timezone": ctx.tz_name,
        "settings": {
            "currency": s.currency, "timezone": s.timezone, "closed_weekdays": list(s.closed_weekdays or []),
            "holiday_country": s.holiday_country, "holding_cost_rate": s.holding_cost_rate,
            "ordering_cost": s.ordering_cost,
        },
        "counts": {
            "suppliers": db.scalar(select(func.count(Supplier.id))) or 0,
            "products": db.scalar(select(func.count(Product.id))) or 0,
            "forecast_products": db.scalar(select(func.count(Product.id)).where(Product.is_forecast_product)) or 0,
            "sales": db.scalar(text("SELECT count(*) FROM sales")) or 0,
            "history_first_day": first,
            "history_last_day": last,
        },
        "dataset_available": dataset_available(),
        "demo_users_active": db.scalar(select(func.count(User.id)).where(
            User.email.like(f"%{DEMO_EMAIL_DOMAIN}"), User.is_active)) or 0,
    }


def _status_after(db: Session) -> dict:
    """status(), then end the read transaction: a switch never leaves locks behind
    (a TRUNCATE elsewhere would wait for them)."""
    result = status(db)
    db.commit()
    return result


def options() -> dict:
    return {
        "timezones": sorted(available_timezones()),
        "holiday_countries": sorted(calendar.supported_countries()),
        "common_currencies": COMMON_CURRENCIES,
    }


# ---------- helpers ----------


def _validate(values: BusinessSettings) -> None:
    try:
        ZoneInfo(values.timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise BadRequestError(f"Unknown time zone '{values.timezone}'.", code="invalid_timezone") from exc
    if values.holiday_country not in calendar.supported_countries():
        raise BadRequestError(f"Unknown holiday country '{values.holiday_country}'.", code="invalid_country")


def _apply_settings(db: Session, values: BusinessSettings) -> None:
    row = _settings_row(db)
    row.currency = values.currency
    row.timezone = values.timezone
    row.closed_weekdays = list(values.closed_weekdays)
    row.holiday_country = values.holiday_country
    row.holding_cost_rate = values.holding_cost_rate
    row.ordering_cost = values.ordering_cost
    # Entered by the owner: the business's own figures, not assumptions.
    row.holding_cost_is_synthetic = False
    row.ordering_cost_is_synthetic = False


def _claim_everything(db: Session) -> None:
    """Hold the clock lock and make sure no job of any kind is pending or running."""
    clock_service.ensure_state(db)
    if not clock_service.try_claim_lock(db):
        db.rollback()
        raise ConflictError("A clock job is running. Try again when it finishes.", code="clock_busy")
    busy = db.scalar(select(func.count(JobRun.id)).where(JobRun.status.in_(job_service.ACTIVE)))
    if busy:
        db.rollback()
        raise ConflictError("Background jobs are still running. Try again when they finish.", code="jobs_running")


def _wipe(db: Session) -> None:
    db.execute(text(f"TRUNCATE {', '.join(cleared_tables())} RESTART IDENTITY CASCADE"))


def _delete_model_files() -> int:
    folder = Path(forecast_service.artifacts_dir())
    removed = 0
    for path in folder.glob("model_run_*.joblib"):
        try:
            path.unlink()
            removed += 1
        except OSError:
            logger.warning("Could not delete %s", path)
    forecast_service.clear_cache()
    return removed


def _check_confirm(given: str, expected: str) -> None:
    if (given or "").strip().upper() != expected:
        raise BadRequestError(f'Type "{expected}" to confirm.', code="confirmation_required")


# ---------- switching ----------


def start_live_setup(db: Session, user: User, confirm: str, values: BusinessSettings,
                     deactivate_demo_users: bool = True) -> dict:
    """SIMULATION -> LIVE (setup). Commits."""
    _check_confirm(confirm, CONFIRM_LIVE)
    if clock_service.is_live(db):
        raise ConflictError("StockWise is already in live mode.", code="already_live")
    _validate(values)
    _claim_everything(db)
    _wipe(db)
    _apply_settings(db, values)
    db.flush()
    if deactivate_demo_users:
        db.execute(update(User).where(User.email.like(f"%{DEMO_EMAIL_DOMAIN}"), User.id != user.id)
                   .values(is_active=False))
    state = clock_service.get_state(db)
    state.mode = ClockMode.LIVE
    state.setup_complete = False
    state.timeline_id += 1
    db.flush()
    ctx = business_service.refresh(db)  # LIVE context: real date in the business's zone
    today = clock_service.get_today(db)
    state.live_since = today
    # start_date / sim_date keep their meaning "the timeline started on": live setup day.
    state.start_date = today
    state.sim_date = today
    state.is_running = False
    db.commit()
    removed = _delete_model_files()
    logger.info("Live setup started by user %s (%s, %s); %d model files removed",
                user.id, ctx.currency, ctx.tz_name, removed)
    return _status_after(db)


def update_settings(db: Session, values: BusinessSettings) -> dict:
    """Change the live business settings (currency, time zone, calendar, costs). Commits."""
    if not clock_service.is_live(db):
        raise ConflictError("Business settings apply to live mode. Start live setup first.", code="not_live")
    _validate(values)
    clock_service.require_clock_idle(db)
    _apply_settings(db, values)
    db.commit()
    business_service.refresh(db)
    return _status_after(db)


def go_live(db: Session, user: User) -> tuple[dict, JobRun | None]:
    """Finish setup: forecasts, recommendations and the nightly refresh start. Commits."""
    from app.services import live_service  # late: live_service imports the job runner chain

    state = clock_service.get_state(db)
    if not clock_service.is_live(db):
        raise ConflictError("Start live setup first.", code="not_live")
    if state.setup_complete:
        raise ConflictError("StockWise is already live.", code="already_live")
    if not db.scalar(select(func.count(Product.id)).where(Product.is_active)):
        raise BadRequestError("Import or add at least one product before going live.", code="no_products")
    clock_service.require_clock_idle(db)
    state.setup_complete = True
    forecast_service.select_live_forecast_products(db)
    db.commit()
    job = live_service.request_nightly(db, "go_live", user)
    return _status_after(db), job


def full_reset(db: Session, user: User, confirm: str, reload_dataset: bool = True) -> tuple[dict, JobRun | None]:
    """Back to SIMULATION (from either mode). Commits."""
    _check_confirm(confirm, CONFIRM_RESET)
    _claim_everything(db)
    _wipe(db)
    row = _settings_row(db)
    defaults = BusinessSettings()
    _apply_settings(db, defaults)
    row.holding_cost_rate = HOLDING_COST_RATE
    row.holding_cost_is_synthetic = True
    row.ordering_cost_is_synthetic = True
    state = clock_service.get_state(db)
    state.mode = ClockMode.SIMULATION
    state.setup_complete = False
    state.live_since = None
    state.start_date = settings.SIM_START_DATE
    state.sim_date = settings.SIM_START_DATE
    state.timeline_id += 1
    state.is_running = False
    db.commit()
    business_service.refresh(db)
    _delete_model_files()
    logger.info("Full reset to simulation by user %s", user.id)
    job = None
    if reload_dataset and dataset_available():
        job = job_service.enqueue(db, RELOAD_JOB, {"start_date": settings.SIM_START_DATE.isoformat()}, user)
    return _status_after(db), job


def reload_dataset(db: Session, start_iso: str) -> dict:
    """The reload job: seed the dataset again (no demo accounts) and start the timeline."""
    from datetime import date

    from app.data import seed

    if clock_service.is_live(db):
        raise ConflictError("Reset to simulation first.", code="live_mode")
    db.commit()  # the seed works in its own sessions
    result = seed.run(reset=True, start_date=date.fromisoformat(start_iso), demo_password="", demo_users=False)
    result.pop("plan", None)
    return {k: v for k, v in result.items() if isinstance(v, (int, float, str, list))}

