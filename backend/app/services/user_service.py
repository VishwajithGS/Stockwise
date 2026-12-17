from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.models.enums import Role
from app.models.user import User
from app.schemas.user import UserUpdate
from app.services.auth_service import lock_user_changes


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.created_at, User.id)))


def get_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found.")
    return user


def update_user(db: Session, user_id: int, data: UserUpdate) -> User:
    lock_user_changes(db)
    user = get_user(db, user_id)
    changes = data.model_dump(exclude_unset=True)

    for field in ("name", "role", "is_active"):
        if field in changes and changes[field] is None:
            raise BadRequestError(f"{field} cannot be empty.")

    loses_owner = user.role == Role.OWNER and user.is_active and (
        changes.get("role", Role.OWNER) != Role.OWNER or changes.get("is_active", True) is False
    )
    if loses_owner:
        other_owners = db.scalar(
            select(func.count(User.id)).where(
                User.role == Role.OWNER, User.is_active.is_(True), User.id != user.id
            )
        )
        if not other_owners:
            raise ConflictError(
                "There must always be at least one active owner.", code="last_owner"
            )

    for field, value in changes.items():
        setattr(user, field, value.strip() if field == "name" else value)
    db.commit()
    db.refresh(user)
    return user
