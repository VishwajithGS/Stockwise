from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models.product import Product
from app.models.supplier import Supplier
from app.schemas.common import Page, PageParams
from app.schemas.supplier import SupplierCreate, SupplierRead, SupplierUpdate
from app.services.query_utils import like_pattern

NON_NULLABLE = {"name", "avg_lead_time_days", "lead_time_std_days", "is_synthetic"}


def _product_count(db: Session, supplier_id: int) -> int:
    return db.scalar(select(func.count(Product.id)).where(Product.supplier_id == supplier_id)) or 0


def _to_read(supplier: Supplier, product_count: int) -> SupplierRead:
    return SupplierRead.model_validate(supplier).model_copy(update={"product_count": product_count})


def list_suppliers(db: Session, *, search: str | None, params: PageParams) -> Page[SupplierRead]:
    count_sq = (
        select(Product.supplier_id, func.count(Product.id).label("n"))
        .group_by(Product.supplier_id)
        .subquery()
    )
    query = select(Supplier, func.coalesce(count_sq.c.n, 0)).outerjoin(
        count_sq, count_sq.c.supplier_id == Supplier.id
    )
    if search and search.strip():
        pattern = like_pattern(search)
        query = query.where(
            or_(
                Supplier.name.ilike(pattern, escape="\\"),
                Supplier.contact_name.ilike(pattern, escape="\\"),
                Supplier.email.ilike(pattern, escape="\\"),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(Supplier.name, Supplier.id).offset(params.offset).limit(params.page_size)
    ).all()
    return Page(
        items=[_to_read(s, n) for s, n in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


def get_supplier_model(db: Session, supplier_id: int) -> Supplier:
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise NotFoundError("Supplier not found.", code="supplier_not_found")
    return supplier


def get_supplier(db: Session, supplier_id: int) -> SupplierRead:
    supplier = get_supplier_model(db, supplier_id)
    return _to_read(supplier, _product_count(db, supplier_id))


def create_supplier(db: Session, data: SupplierCreate) -> SupplierRead:
    supplier = Supplier(**data.model_dump())
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    return _to_read(supplier, 0)


def update_supplier(db: Session, supplier_id: int, data: SupplierUpdate) -> SupplierRead:
    supplier = get_supplier_model(db, supplier_id)
    changes = data.model_dump(exclude_unset=True)
    for field, value in changes.items():
        if field in NON_NULLABLE and value is None:
            raise BadRequestError(f"{field} cannot be empty.")
        setattr(supplier, field, value)
    db.commit()
    db.refresh(supplier)
    return _to_read(supplier, _product_count(db, supplier_id))


def delete_supplier(db: Session, supplier_id: int) -> None:
    supplier = get_supplier_model(db, supplier_id)
    count = _product_count(db, supplier_id)
    if count:
        raise ConflictError(
            f"This supplier is used by {count} product(s). Reassign them first.",
            code="supplier_in_use",
            details={"product_count": count},
        )
    db.delete(supplier)
    db.commit()
