from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_manager
from app.core.db import get_db
from app.schemas.common import PageParams
from app.schemas.lost_sale import LostSalesPage
from app.services import lost_sale_service

router = APIRouter(prefix="/lost-sales", tags=["lost sales"], dependencies=[Depends(require_manager)])


@router.get("", response_model=LostSalesPage)
def list_lost_sales(
    date_from: date | None = None,
    date_to: date | None = None,
    product_id: int | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Estimated lost sales (demand not filled because of stockouts), up to simulated today."""
    return lost_sale_service.list_lost_sales(
        db,
        date_from=date_from,
        date_to=date_to,
        product_id=product_id,
        params=PageParams(page=page, page_size=page_size),
    )
