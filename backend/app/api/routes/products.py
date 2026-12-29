from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_manager
from app.core.db import get_db
from app.models.user import User
from app.schemas.basket import FrequentlyBoughtWith
from app.schemas.common import Page, PageParams
from app.schemas.decision import ProductDecision
from app.schemas.product import ProductCreate, ProductRead, ProductStatus, ProductUpdate
from app.schemas.stock import StockAdjustmentCreate, StockAdjustmentResult, StockMovementRead
from app.services import basket_service, decision_service, product_service

router = APIRouter(prefix="/products", tags=["products"])


@router.get("", response_model=Page[ProductRead], dependencies=[Depends(get_current_user)])
def list_products(
    search: str | None = Query(None, max_length=100, description="Matches SKU or name"),
    category_id: int | None = None,
    supplier_id: int | None = None,
    forecast: bool | None = Query(None, description="Only forecast products (true) or only others (false)"),
    status_: ProductStatus = Query(ProductStatus.active, alias="status"),
    sort: str = Query(
        "name",
        description="Field to sort by; prefix with '-' for descending, e.g. -current_stock",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return product_service.list_products(
        db,
        search=search,
        category_id=category_id,
        supplier_id=supplier_id,
        forecast=forecast,
        status=status_,
        sort=sort,
        params=PageParams(page=page, page_size=page_size),
    )


@router.post("", response_model=ProductRead, status_code=status.HTTP_201_CREATED)
def create_product(
    data: ProductCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_manager),
):
    return product_service.create_product(db, data, user)


@router.get("/{product_id}", response_model=ProductRead, dependencies=[Depends(get_current_user)])
def get_product(product_id: int, db: Session = Depends(get_db)):
    return product_service.get_product(db, product_id)


@router.patch("/{product_id}", response_model=ProductRead, dependencies=[Depends(require_manager)])
def update_product(product_id: int, data: ProductUpdate, db: Session = Depends(get_db)):
    return product_service.update_product(db, product_id, data)


@router.post(
    "/{product_id}/deactivate", response_model=ProductRead, dependencies=[Depends(require_manager)]
)
def deactivate_product(product_id: int, db: Session = Depends(get_db)):
    return product_service.set_active(db, product_id, False)


@router.post(
    "/{product_id}/activate", response_model=ProductRead, dependencies=[Depends(require_manager)]
)
def activate_product(product_id: int, db: Session = Depends(get_db)):
    return product_service.set_active(db, product_id, True)


@router.get(
    "/{product_id}/movements",
    response_model=Page[StockMovementRead],
    dependencies=[Depends(get_current_user)],
)
def list_movements(
    product_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return product_service.list_movements(db, product_id, PageParams(page=page, page_size=page_size))


@router.post(
    "/{product_id}/adjustments",
    response_model=StockAdjustmentResult,
    status_code=status.HTTP_201_CREATED,
)
def adjust_stock(
    product_id: int,
    data: StockAdjustmentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_manager),
):
    """Manual stock correction. A written reason (note) is required."""
    return product_service.adjust_stock(db, product_id, change=data.change, note=data.note, user=user)


@router.get(
    "/{product_id}/decision",
    response_model=ProductDecision,
    dependencies=[Depends(require_manager)],
)
def product_decision(product_id: int, db: Session = Depends(get_db)):
    """Status, stockout risk and the current recommendations for one product, as of today."""
    return decision_service.product_decision(db, product_id)


@router.get(
    "/{product_id}/frequently-bought-with",
    response_model=FrequentlyBoughtWith,
    dependencies=[Depends(require_manager)],
)
def frequently_bought_with(product_id: int, db: Session = Depends(get_db)):
    """Top market basket rules whose antecedent is exactly this product."""
    return basket_service.frequently_bought_with(db, product_id)
