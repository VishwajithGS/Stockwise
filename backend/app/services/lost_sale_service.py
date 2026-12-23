"""Estimated lost sales: demand the replay could not fill (never past simulated today)."""

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.lost_sale import LostSale
from app.schemas.common import PageParams
from app.schemas.lost_sale import LostSaleRead, LostSalesPage, LostSalesTotals
from app.services import clock_service
from app.services.sale_service import check_date_range


def list_lost_sales(
    db: Session,
    *,
    date_from: date | None,
    date_to: date | None,
    product_id: int | None,
    params: PageParams,
) -> LostSalesPage:
    check_date_range(date_from, date_to)
    conditions = [LostSale.occurred_on <= clock_service.get_today(db)]
    if date_from:
        conditions.append(LostSale.occurred_on >= date_from)
    if date_to:
        conditions.append(LostSale.occurred_on <= date_to)
    if product_id is not None:
        conditions.append(LostSale.product_id == product_id)

    lines, units, revenue = db.execute(
        select(
            func.count(LostSale.id),
            func.coalesce(func.sum(LostSale.quantity), 0),
            func.coalesce(func.sum(LostSale.lost_revenue), 0),
        ).where(*conditions)
    ).one()
    rows = db.scalars(
        select(LostSale)
        .where(*conditions)
        .options(selectinload(LostSale.product))
        .order_by(LostSale.occurred_on.desc(), LostSale.demand_at.desc(), LostSale.id.desc())
        .offset(params.offset)
        .limit(params.page_size)
    ).all()
    return LostSalesPage(
        items=[LostSaleRead.model_validate(r) for r in rows],
        total=lines,
        page=params.page,
        page_size=params.page_size,
        totals=LostSalesTotals(
            lines=lines, units=int(units), lost_revenue=Decimal(revenue).quantize(Decimal("0.01"))
        ),
    )
