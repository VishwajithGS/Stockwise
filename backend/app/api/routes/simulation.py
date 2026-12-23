from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_manager, require_owner
from app.core.db import get_db
from app.core.errors import BadRequestError
from app.models.user import User
from app.schemas.job import JobRead
from app.schemas.simulation import AdvanceRequest, ClockRead, StartDateRequest
from app.services import simulation_service

router = APIRouter(prefix="/simulation", tags=["simulation"])


@router.get("/clock", response_model=ClockRead, dependencies=[Depends(get_current_user)])
def get_clock(db: Session = Depends(get_db)):
    """The simulated "today" the whole app uses for business logic."""
    return simulation_service.clock_status(db)


@router.post("/start-date", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def set_start_date(
    data: StartDateRequest, db: Session = Depends(get_db), user: User = Depends(require_owner)
):
    """Start a new timeline (OWNER). Runs as a background job; poll GET /jobs/{id}."""
    if not data.confirm:
        raise BadRequestError(
            "Confirm the reset: it deletes all sales, lost sales, purchase orders and stock "
            "movements of the current timeline.",
            code="confirmation_required",
        )
    return simulation_service.request_start_date(db, data.start_date, user)


@router.post("/advance", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def advance(data: AdvanceRequest, db: Session = Depends(get_db), user: User = Depends(require_manager)):
    """Replay the next 1, 7 or 30 days. Runs as a background job; poll GET /jobs/{id}."""
    return simulation_service.request_advance(db, data.days, user)
