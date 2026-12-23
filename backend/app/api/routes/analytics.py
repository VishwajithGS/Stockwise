from datetime import date
from typing import Literal

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_manager
from app.core.db import get_db
from app.models.user import User
from app.schemas.analytics import (
    FinancialAnalytics,
    InventoryHealthPage,
    SalesAnalytics,
    SeasonalityAnalytics,
)
from app.schemas.basket import BasketRunRequest, BasketStatus, RulesPage
from app.schemas.job import JobRead
from app.services import analytics_service, basket_service
from app.services.analytics_service import Filters
from app.services.inventory_health import HealthStatus

router = APIRouter(prefix="/analytics", tags=["analytics"])


def filters(
    category_id: int | None = Query(None, description="Only products in this category"),
    product_id: int | None = Query(None, description="Only this product"),
) -> Filters:
    return Filters(category_id=category_id, product_id=product_id)


@router.get("/sales", response_model=SalesAnalytics, dependencies=[Depends(get_current_user)])
def sales(
    date_from: date | None = Query(None, description="Default: 90 days before date_to"),
    date_to: date | None = Query(None, description="Default and maximum: simulated today"),
    granularity: Literal["day", "week", "month"] = "day",
    f: Filters = Depends(filters),
    db: Session = Depends(get_db),
):
    """Revenue and units over time, top products and categories, growth vs the
    previous period of equal length. Sales up to the end of simulated today."""
    return analytics_service.sales_analytics(
        db, date_from=date_from, date_to=date_to, filters=f, granularity=granularity
    )


@router.get("/financial", response_model=FinancialAnalytics, dependencies=[Depends(require_manager)])
def financial(
    date_from: date | None = None,
    date_to: date | None = None,
    f: Filters = Depends(filters),
    db: Session = Depends(get_db),
):
    """Revenue, gross profit and margin, inventory value, slow-moving capital,
    holding cost and estimated lost revenue. Costs are synthetic."""
    return analytics_service.financial_analytics(db, date_from=date_from, date_to=date_to, filters=f)


@router.get("/inventory-health", response_model=InventoryHealthPage, dependencies=[Depends(require_manager)])
def inventory_health(
    status_: HealthStatus | None = Query(None, alias="status"),
    search: str | None = Query(None, max_length=100),
    sort: str = Query("status", description="name, sku, status, current_stock, stock_value, avg_daily_sales, "
                      "days_of_cover, sell_through, turnover, stockout_days; prefix - for descending"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    f: Filters = Depends(filters),
    db: Session = Depends(get_db),
):
    """Health of every active product as of simulated today (date ranges don't apply)."""
    return analytics_service.inventory_health(
        db, filters=f, status=status_, search=search, sort=sort, page=page, page_size=page_size
    )


@router.get("/seasonality", response_model=SeasonalityAnalytics, dependencies=[Depends(get_current_user)])
def seasonality(
    date_from: date | None = Query(None, description="Default: the first sale"),
    date_to: date | None = None,
    f: Filters = Depends(filters),
    db: Session = Depends(get_db),
):
    """Weekday x month heatmap and monthly revenue per year (per open day)."""
    return analytics_service.seasonality(db, date_from=date_from, date_to=date_to, filters=f)


# ---------- market basket ----------


@router.get("/basket", response_model=BasketStatus, dependencies=[Depends(require_manager)])
def basket_status(db: Session = Depends(get_db)):
    return basket_service.status(db)


@router.post("/basket/run", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def run_basket(
    body: BasketRunRequest = Body(default_factory=BasketRunRequest),
    db: Session = Depends(get_db),
    user: User = Depends(require_manager),
):
    """Queue a market basket analysis for simulated today (holds the clock lock
    while it runs; 409 clock_busy if the clock is busy)."""
    return basket_service.request_run(db, body.to_params(), user)


@router.get("/basket/rules", response_model=RulesPage, dependencies=[Depends(require_manager)])
def basket_rules(
    search: str | None = Query(None, max_length=100, description="Product SKU or name, on either side"),
    product_id: int | None = None,
    min_lift: float | None = Query(None, ge=0),
    min_confidence: float | None = Query(None, ge=0, le=1),
    sort: str = Query("-lift", description="lift, confidence, support or leverage; prefix - for descending"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return basket_service.list_rules(
        db, search=search, product_id=product_id, min_lift=min_lift, min_confidence=min_confidence,
        sort=sort, page=page, page_size=page_size,
    )
