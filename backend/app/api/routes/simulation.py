from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.schemas.stock import ClockRead
from app.services import clock_service

router = APIRouter(prefix="/simulation", tags=["simulation"], dependencies=[Depends(get_current_user)])


@router.get("/clock", response_model=ClockRead)
def get_clock(db: Session = Depends(get_db)):
    """The simulated "today" the whole app uses for business logic."""
    return ClockRead(today=clock_service.get_today(db), is_default=clock_service.is_default(db))
