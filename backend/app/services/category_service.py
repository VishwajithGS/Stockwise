from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.models.category import Category
from app.schemas.category import CategoryCreate


def list_categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.name)))


def ensure_exists(db: Session, category_id: int) -> None:
    if db.get(Category, category_id) is None:
        raise NotFoundError("Category not found.", code="category_not_found")


def create_category(db: Session, data: CategoryCreate) -> Category:
    exists = db.scalar(select(Category.id).where(func.lower(Category.name) == data.name.lower()))
    if exists is not None:
        raise ConflictError("A category with this name already exists.", code="category_exists")
    category = Category(name=data.name)
    db.add(category)
    db.commit()
    db.refresh(category)
    return category
