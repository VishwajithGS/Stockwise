"""Test setup.

Tests run against a real PostgreSQL database (TEST_DATABASE_URL, default
stockwise_test on the docker-compose container) because row locking
(SELECT ... FOR UPDATE) cannot be tested on SQLite. The schema is rebuilt from
the Alembic migrations once per run, and every table is emptied after each test.
"""

from collections.abc import Iterator
from datetime import date, datetime, timezone
from decimal import Decimal
from itertools import count
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core import db as core_db
from app.core.db import get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.core import business
from app.models import Base, HistoricalSale, Product, Role, User
from app.models.enums import MovementReason
from app.services.inventory_service import apply_stock_change

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_PASSWORD = "password123"

# Fast hashing for tests only.
settings.BCRYPT_ROUNDS = 4
# Background jobs run inside the request that starts them, so tests are deterministic.
settings.JOBS_RUN_INLINE = True
# Decision runs are tested in test_decision_service.py, which turns them on.
settings.DECISIONS_AFTER_CLOCK_JOBS = False
# Model files and reports from tests go to a temporary folder, never backend/artifacts.
import tempfile as _tempfile  # noqa: E402

settings.ARTIFACTS_DIR = Path(_tempfile.mkdtemp(prefix="stockwise-test-artifacts-"))

_test_url = make_url(settings.TEST_DATABASE_URL)
if not (_test_url.database or "").endswith("_test"):
    raise RuntimeError(
        f"Refusing to run: TEST_DATABASE_URL database '{_test_url.database}' must end in '_test' "
        "because the test suite wipes it."
    )
if make_url(settings.DATABASE_URL).database == _test_url.database:
    raise RuntimeError("TEST_DATABASE_URL must point to a different database than DATABASE_URL.")

engine = create_engine(settings.TEST_DATABASE_URL, pool_size=10, max_overflow=20)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
# The job runner and startup recovery open sessions via app.core.db.SessionLocal.
core_db.SessionLocal = TestingSessionLocal


@pytest.fixture(scope="session", autouse=True)
def _schema() -> Iterator[None]:
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = settings.TEST_DATABASE_URL
    command.upgrade(cfg, "head")
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    yield
    # Every table of the models, so a table added later is emptied too.
    tables = ", ".join(sorted(Base.metadata.tables))
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    # A live-mode test sets the business context in this thread: never let it leak.
    business.set_context(business.SIMULATION_CONTEXT)


@pytest.fixture
def db() -> Iterator[Session]:
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def session_factory():
    return TestingSessionLocal


@pytest.fixture
def client() -> Iterator[TestClient]:
    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


# ---------- factories ----------

_seq = count(1)


@pytest.fixture
def make_user(db: Session):
    def _make(role: Role = Role.SALES_STAFF, *, email: str | None = None, is_active: bool = True) -> User:
        n = next(_seq)
        user = User(
            name=f"{role.value.title()} {n}",
            email=email or f"user{n}@example.com",
            password_hash=hash_password(TEST_PASSWORD),
            role=role,
            is_active=is_active,
        )
        db.add(user)
        db.commit()
        return user

    return _make


@pytest.fixture
def make_product(db: Session):
    def _make(*, stock: int = 0, sku: str | None = None, name: str | None = None, **fields) -> Product:
        n = next(_seq)
        product = Product(
            sku=sku or f"SKU-{n}",
            name=name or f"Product {n}",
            unit_price=fields.pop("unit_price", Decimal("2.50")),
            unit_cost=fields.pop("unit_cost", Decimal("1.00")),
            current_stock=0,
            **fields,
        )
        db.add(product)
        db.flush()
        if stock:
            apply_stock_change(
                db, product_id=product.id, change=stock, reason=MovementReason.INITIAL
            )
        db.commit()
        return product

    return _make


def auth_headers(user: User) -> dict[str, str]:
    token, _ = create_access_token(user_id=user.id, role=user.role.value)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def headers_for():
    return auth_headers


# ---------- dataset history and the simulation clock ----------

START = date(2011, 1, 3)


def at(d: date, hour: int = 12, minute: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=timezone.utc)


@pytest.fixture
def add_history(db: Session):
    """Add a historical_sales line (dataset demand) for a product on a day."""
    seq = count(1)

    def _add(product: Product, day: date, qty: int, hour: int = 12, price: str = "1.50",
             minute: int = 0) -> None:
        db.add(
            HistoricalSale(
                product_id=product.id,
                invoice_no=f"H{next(seq)}",
                sold_at=at(day, hour, minute),
                quantity=qty,
                unit_price=Decimal(price),
            )
        )
        db.commit()

    return _add


@pytest.fixture
def history_span(add_history, make_product):
    """Anchor product with sales at both ends of the dataset span, so the allowed
    start range (first day + 90 days .. last day) comfortably contains START."""
    anchor = make_product(sku="ANCHOR")
    add_history(anchor, date(2009, 12, 1), 1)
    add_history(anchor, date(2011, 12, 9), 1)
    return anchor
