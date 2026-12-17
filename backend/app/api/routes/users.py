from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_owner
from app.core.db import get_db
from app.schemas.user import UserRead, UserUpdate
from app.services import user_service

# Users are created via POST /api/auth/register (OWNER only after the first user).
router = APIRouter(prefix="/users", tags=["users"], dependencies=[Depends(require_owner)])


@router.get("", response_model=list[UserRead])
def list_users(db: Session = Depends(get_db)):
    return user_service.list_users(db)


@router.patch("/{user_id}", response_model=UserRead)
def update_user(user_id: int, data: UserUpdate, db: Session = Depends(get_db)):
    return user_service.update_user(db, user_id, data)
