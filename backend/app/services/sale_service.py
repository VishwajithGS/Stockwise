"""Sales the business has made: listing (never past simulated today) and manual sales."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, insert, select, text
from sqlalchemy.orm import Session, selectinload

from app.core.errors import BadRequestError, NotFoundError
from app.models.enums import MovementReason, SaleSource
from app.models.product import Product
from app.models.sale import Sale
from app.models.user import User
from app.schemas.common import PageParams
from app.schemas.sale import ManualSaleCreate, ManualSaleResult, SaleRead, SalesPage, SalesTotals
from app.services import clock_service, inventory_service
from app.services.inventory_service import StockChange


def check_date_range(date_from: date | None, date_to: date | None) -> None:
    if date_from and date_to and date_from > date_to:
        raise BadRequestError("The start date must be on or before the end date.", code="invalid_date_range")


def list_sales(
    db: Session,
    *,
    date_from: date | None,
    date_to: date | None,
    product_id: int | None,
    source: SaleSource | None,
    params: PageParams,
) -> SalesPage:
    check_date_range(date_from, date_to)
    # Never show anything after the end of simulated today.
    conditions = [Sale.sold_at < clock_service.visible_until(db)]
    if date_from:
        conditions.append(Sale.sold_at >= clock_service.day_start(date_from))
    if date_to:
        conditions.append(Sale.sold_at < clock_service.day_start(date_to + timedelta(days=1)))
    if product_id is not None:
        conditions.append(Sale.product_id == product_id)
    if source is not None:
        conditions.append(Sale.source == source)

    lines, units, revenue = db.execute(
        select(
            func.count(Sale.id),
            func.coalesce(func.sum(Sale.quantity), 0),
            func.coalesce(func.sum(Sale.quantity * Sale.unit_price), 0),
        ).where(*conditions)
    ).one()
    sales = db.scalars(
        select(Sale)
        .where(*conditions)
        .options(selectinload(Sale.product))
        .order_by(Sale.sold_at.desc(), Sale.id.desc())
        .offset(params.offset)
        .limit(params.page_size)
    ).all()
    return SalesPage(
        items=[SaleRead.model_validate(s) for s in sales],
        total=lines,
        page=params.page,
        page_size=params.page_size,
        totals=SalesTotals(
            lines=lines, units=int(units), revenue=Decimal(revenue).quantize(Decimal("0.01"))
        ),
    )


def record_manual_sale(db: Session, data: ManualSaleCreate, user: User) -> ManualSaleResult:
    """Sell one or more products now, at their list prices. All lines succeed or
    none do: insufficient stock on any line raises 409 and nothing is written."""
    clock_service.require_clock_idle(db)
    ids = [line.product_id for line in data.lines]
    if len(set(ids)) != len(ids):
        raise BadRequestError("Each product can appear only once in a sale.", code="duplicate_product")

    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(ids)))}
    missing = [i for i in ids if i not in products]
    if missing:
        raise NotFoundError("Product not found.", details={"product_ids": missing})
    inactive = [products[i].sku for i in ids if not products[i].is_active]
    if inactive:
        raise BadRequestError(
            "Inactive products cannot be sold.", code="product_inactive", details={"skus": inactive}
        )

    number = db.scalar(text("SELECT nextval('manual_sale_invoice_seq')"))
    invoice_no = f"MAN-{number:06d}"
    sold_at = clock_service.get_now(db)
    inventory_service.apply_stock_changes(
        db,
        [
            StockChange(
                product_id=line.product_id,
                change=-line.quantity,
                reason=MovementReason.SALE,
                reference_id=invoice_no,
                user_id=user.id,
                occurred_at=sold_at,
            )
            for line in data.lines
        ],
    )
    sale_ids = db.scalars(
        insert(Sale).returning(Sale.id),
        [
            {
                "product_id": line.product_id,
                "quantity": line.quantity,
                "unit_price": products[line.product_id].unit_price,
                "invoice_no": invoice_no,
                "sold_at": sold_at,
                "source": SaleSource.MANUAL,
                "user_id": user.id,
            }
            for line in data.lines
        ],
    ).all()
    db.commit()

    sales = db.scalars(
        select(Sale).where(Sale.id.in_(sale_ids)).options(selectinload(Sale.product)).order_by(Sale.id)
    ).all()
    reads = [SaleRead.model_validate(s) for s in sales]
    return ManualSaleResult(
        invoice_no=invoice_no,
        sold_at=sold_at,
        lines=reads,
        total_units=sum(r.quantity for r in reads),
        total_revenue=sum((r.line_total for r in reads), Decimal("0.00")),
    )
