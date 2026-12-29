from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import require_manager
from app.core.db import get_db
from app.models.user import User
from app.schemas.forecast import (
    EvaluationRead,
    ForecastAccuracy,
    ForecastExplanationRead,
    ForecastOverview,
    ModelPerformance,
    ProductForecast,
)
from app.schemas.job import JobRead
from app.services import forecast_service

router = APIRouter(prefix="/forecasts", tags=["forecasts"], dependencies=[Depends(require_manager)])



@router.get("", response_model=ForecastOverview)
def overview(db: Session = Depends(get_db)):
    """Forecast products with their group, model and next 7/30-day forecast."""
    return forecast_service.overview(db)


@router.get("/performance", response_model=ModelPerformance)
def performance(db: Session = Depends(get_db)):
    """The current model's validation results against the baselines, per group."""
    return forecast_service.performance(db)


@router.get("/accuracy", response_model=ForecastAccuracy)
def accuracy(
    product_id: int | None = None,
    lead: Literal["1-7", "8-14", "15-30", "all"] = "1-7",
    db: Session = Depends(get_db),
):
    """Past forecasts against the demand that has happened since (up to today)."""
    return forecast_service.accuracy(db, product_id=product_id, lead=lead)


@router.get("/evaluation", response_model=EvaluationRead)
def evaluation(db: Session = Depends(get_db)):
    """The offline evaluation report, limited to folds that ended by simulated today."""
    return forecast_service.evaluation(db)


@router.post("/train", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def train(db: Session = Depends(get_db), user: User = Depends(require_manager)):
    """Retrain on demand up to today, then regenerate forecasts (background job)."""
    return forecast_service.request_train(db, user)


@router.get("/{product_id}", response_model=ProductForecast)
def product_forecast(product_id: int, horizon: int = Query(30, description="7, 14 or 30 days"), db: Session = Depends(get_db)):
    return forecast_service.product_forecast(db, product_id, horizon)


@router.get("/{product_id}/explanation", response_model=ForecastExplanationRead)
def product_explanation(product_id: int, horizon: int = Query(30, description="7, 14 or 30 days"), db: Session = Depends(get_db)):
    """The main drivers of a product's forecast, in plain words."""
    return forecast_service.product_explanation(db, product_id, horizon)
