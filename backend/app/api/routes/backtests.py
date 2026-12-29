from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import require_manager
from app.core.db import get_db
from app.models.user import User
from app.schemas.backtest import (
    BacktestCreate,
    BacktestDefaults,
    BacktestList,
    BacktestProductTable,
    BacktestRunDetail,
    BacktestSeries,
    BacktestStarted,
)
from app.services import backtest_service

router = APIRouter(prefix="/backtests", tags=["backtests"], dependencies=[Depends(require_manager)])


@router.get("/defaults", response_model=BacktestDefaults)
def defaults(db: Session = Depends(get_db)):
    """Default periods and costs, the allowed date range and the forecast products."""
    return backtest_service.defaults(db)


@router.get("", response_model=BacktestList)
def list_runs(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    """Backtest runs whose test period ended on or before simulated today, newest first."""
    return backtest_service.list_runs(db, limit)


@router.post("", response_model=BacktestStarted, status_code=status.HTTP_202_ACCEPTED)
def start(body: BacktestCreate, db: Session = Depends(get_db), user: User = Depends(require_manager)):
    """Queue a backtest (background job). 409 while another backtest is running."""
    run, job = backtest_service.start(db, body, user)
    return {"run": backtest_service.summary_view(db, run), "job": job}


@router.get("/{run_id}", response_model=BacktestRunDetail)
def get_run(run_id: int, db: Session = Depends(get_db)):
    return backtest_service.get_run(db, run_id)


@router.get("/{run_id}/products", response_model=BacktestProductTable)
def products(run_id: int, db: Session = Depends(get_db)):
    """Per-product results, sorted by how much the ML strategy saved against the moving average."""
    return backtest_service.product_table(db, run_id)


@router.get("/{run_id}/products/{product_id}/series", response_model=BacktestSeries)
def series(run_id: int, product_id: int, db: Session = Depends(get_db)):
    """Daily end-of-day stock, lost units and orders for one product under each strategy."""
    return backtest_service.product_series(db, run_id, product_id)
