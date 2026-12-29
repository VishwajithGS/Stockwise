from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.enums import AlertType
from app.models.user import User
from app.schemas.decision import AlertList, AlertReadResult, UnreadCount
from app.services import alert_service

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=AlertList)
def list_alerts(
    active: bool = True,
    type: AlertType | None = None,
    unread: bool | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Active (or resolved) alerts, unread and most severe first. Sales staff see
    stockout risk alerts only."""
    return alert_service.list_alerts(db, user, active=active, type=type, unread=unread, page=page, page_size=page_size)


@router.get("/unread-count", response_model=UnreadCount)
def unread_count(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"unread": alert_service.unread_count(db, user)}


@router.post("/read-all", response_model=UnreadCount)
def read_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Mark every active alert you can see as read (read state is shared by the team)."""
    return alert_service.mark_all_read(db, user)


@router.post("/{alert_id}/read", response_model=AlertReadResult)
def mark_read(alert_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return alert_service.mark_read(db, user, alert_id)
