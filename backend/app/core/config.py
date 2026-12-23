"""Application settings, loaded from environment variables and backend/.env."""

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "StockWise API"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"

    DATABASE_URL: str = "postgresql+psycopg://stockwise:stockwise@localhost:5433/stockwise"
    TEST_DATABASE_URL: str = (
        "postgresql+psycopg://stockwise:stockwise@localhost:5433/stockwise_test"
    )

    JWT_SECRET_KEY: str = "dev-only-insecure-secret-change-me"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 480  # 8 hours

    BCRYPT_ROUNDS: int = 12

    # Comma-separated; kept as a string so it is easy to set in .env
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Default start date for the simulation clock, and the fallback "today" when no
    # simulation_state row exists yet (a Monday; Online Retail II runs Dec 2009 - Dec 2011)
    SIM_START_DATE: date = date(2011, 1, 3)
    # Starting stock when the clock is (re)set to date D: STARTING_STOCK_DAYS days of
    # each product's average daily demand over the STARTING_STOCK_WINDOW_DAYS before D.
    STARTING_STOCK_DAYS: int = 14
    STARTING_STOCK_WINDOW_DAYS: int = 90
    # Seed for every synthetic value (suppliers, costs, lead-time variation)
    SYNTHETIC_SEED: int = 42

    # Background jobs (app/jobs). JOBS_RUN_INLINE runs a job inside the request that
    # starts it, instead of on the scheduler thread: used by the tests.
    JOB_WORKERS: int = 2
    JOBS_RUN_INLINE: bool = False

    # Sales CSV import limits
    IMPORT_MAX_BYTES: int = 2_000_000
    IMPORT_MAX_ROWS: int = 5_000

    CURRENCY: str = "GBP"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
