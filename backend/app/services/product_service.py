from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models.enums import MovementReason
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.models.user import User
from app.schemas.common import Page, PageParams
from app.schemas.product import ProductCreate, ProductRead, ProductStatus, ProductUpdate
from app.schemas.stock import StockAdjustmentResult, StockMovementRead
from app.services import category_service, purchase_order_service, supplier_service
from app.services.inventory_service import apply_stock_change
from app.services.query_utils import like_pattern

SORT_FIELDS = {
    "name": Product.name,
    "sku": Product.sku,
    "current_stock": Product.current_stock,
    "unit_price": Product.unit_price,
    "unit_cost": Product.unit_cost,
    "created_at": Product.created_at,
    "updated_at": Product.updated_at,
}

NON_NULLABLE = {
    "sku",
    "name",
    "unit_price",
    "unit_cost",
    "service_level",
    "review_period_days",
    "is_synthetic_cost",
}


def _with_relations(query):
    return query.options(selectinload(Product.category), selectinload(Product.supplier))


def list_products(
    db: Session,
    *,
    search: str | None,
    category_id: int | None,
    supplier_id: int | None,
    status: ProductStatus,
    forecast: bool | None = None,
    sort: str,
    params: PageParams,
) -> Page[ProductRead]:
    query = select(Product)
    if search and search.strip():
        pattern = like_pattern(search)
        query = query.where(
            or_(Product.sku.ilike(pattern, escape="\\"), Product.name.ilike(pattern, escape="\\"))
        )
    if category_id is not None:
        query = query.where(Product.category_id == category_id)
    if supplier_id is not None:
        query = query.where(Product.supplier_id == supplier_id)
    if forecast is not None:
        query = query.where(Product.is_forecast_product.is_(forecast))
    if status == ProductStatus.active:
        query = query.where(Product.is_active.is_(True))
    elif status == ProductStatus.inactive:
        query = query.where(Product.is_active.is_(False))

    descending = sort.startswith("-")
    field = sort.lstrip("-")
    column = SORT_FIELDS.get(field)
    if column is None:
        raise BadRequestError(
            f"Cannot sort by '{field}'.",
            code="invalid_sort",
            details={"allowed": sorted(SORT_FIELDS)},
        )
    order = column.desc() if descending else column.asc()

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    products = db.scalars(
        _with_relations(query)
        .order_by(order, Product.id)
        .offset(params.offset)
        .limit(params.page_size)
    ).all()
    on_order = purchase_order_service.on_order_by_product(db, [p.id for p in products])
    return Page(
        items=[_read(p, on_order) for p in products],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


def get_product_model(db: Session, product_id: int) -> Product:
    product = db.scalar(
        _with_relations(select(Product))
        .where(Product.id == product_id)
        .execution_options(populate_existing=True)
    )
    if product is None:
        raise NotFoundError("Product not found.")
    return product


def _read(product: Product, on_order: dict[int, int]) -> ProductRead:
    read = ProductRead.model_validate(product)
    read.on_order = on_order.get(product.id, 0)
    return read


def get_product(db: Session, product_id: int) -> ProductRead:
    product = get_product_model(db, product_id)
    return _read(product, purchase_order_service.on_order_by_product(db, [product.id]))


def _check_references(db: Session, values: dict) -> None:
    if values.get("category_id") is not None:
        category_service.ensure_exists(db, values["category_id"])
    if values.get("supplier_id") is not None:
        supplier_service.get_supplier_model(db, values["supplier_id"])


def _check_sku_free(db: Session, sku: str, exclude_id: int | None = None) -> None:
    query = select(Product.id).where(func.lower(Product.sku) == sku.lower())
    if exclude_id is not None:
        query = query.where(Product.id != exclude_id)
    if db.scalar(query) is not None:
        raise ConflictError(f"SKU '{sku}' is already in use.", code="sku_taken")


def create_product(db: Session, data: ProductCreate, user: User) -> ProductRead:
    values = data.model_dump(exclude={"initial_stock"})
    _check_sku_free(db, values["sku"])
    _check_references(db, values)

    product = Product(**values, current_stock=0, is_active=True)
    db.add(product)
    db.flush()
    if data.initial_stock > 0:
        apply_stock_change(
            db,
            product_id=product.id,
            change=data.initial_stock,
            reason=MovementReason.INITIAL,
            user_id=user.id,
            note="Opening stock",
        )
    db.commit()
    return get_product(db, product.id)


def update_product(db: Session, product_id: int, data: ProductUpdate) -> ProductRead:
    product = get_product_model(db, product_id)
    changes = data.model_dump(exclude_unset=True)
    for field, value in changes.items():
        if field in NON_NULLABLE and value is None:
            raise BadRequestError(f"{field} cannot be empty.")
    if "sku" in changes:
        _check_sku_free(db, changes["sku"], exclude_id=product_id)
    _check_references(db, changes)

    for field, value in changes.items():
        setattr(product, field, value)
    db.commit()
    return get_product(db, product_id)


def set_active(db: Session, product_id: int, active: bool) -> ProductRead:
    product = get_product_model(db, product_id)
    product.is_active = active
    db.commit()
    return get_product(db, product_id)


def list_movements(db: Session, product_id: int, params: PageParams) -> Page[StockMovementRead]:
    get_product_model(db, product_id)
    base = select(StockMovement).where(StockMovement.product_id == product_id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    movements = db.scalars(
        base.options(selectinload(StockMovement.user))
        .order_by(StockMovement.occurred_at.desc(), StockMovement.id.desc())
        .offset(params.offset)
        .limit(params.page_size)
    ).all()
    return Page(
        items=[StockMovementRead.model_validate(m) for m in movements],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


def adjust_stock(
    db: Session, product_id: int, *, change: int, note: str, user: User
) -> StockAdjustmentResult:
    movement = apply_stock_change(
        db,
        product_id=product_id,
        change=change,
        reason=MovementReason.ADJUSTMENT,
        user_id=user.id,
        note=note,
    )
    db.commit()
    movement = db.scalar(
        select(StockMovement)
        .options(selectinload(StockMovement.user))
        .where(StockMovement.id == movement.id)
        .execution_options(populate_existing=True)
    )
    return StockAdjustmentResult(
        product=get_product(db, product_id),
        movement=StockMovementRead.model_validate(movement),
    )
