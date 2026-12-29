from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import require_manager
from app.core.db import get_db
from app.models.enums import RecommendationStatus, RecommendationType
from app.models.user import User
from app.schemas.decision import (
    CreatePORequest,
    CreatePOResult,
    DecisionStatus,
    RecalculateRead,
    RecalculateRequest,
    RecommendationList,
    RecommendationRead,
)
from app.schemas.job import JobRead
from app.services import decision_service

router = APIRouter(prefix="/recommendations", tags=["recommendations"], dependencies=[Depends(require_manager)])


@router.get("", response_model=RecommendationList)
def list_recommendations(
    type: RecommendationType = RecommendationType.REORDER,
    status_: RecommendationStatus = Query(RecommendationStatus.OPEN, alias="status"),
    supplier_id: int | None = None,
    search: str | None = Query(None, max_length=100),
    sort: str = "urgency",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Recommendations of one type as of today, with counts per supplier."""
    return decision_service.list_recommendations(
        db, type=type, status=status_, supplier_id=supplier_id, search=search, sort=sort,
        page=page, page_size=page_size,
    )


@router.get("/status", response_model=DecisionStatus)
def decision_status(db: Session = Depends(get_db)):
    """When the recommendations were computed, whether they are stale, and counts."""
    return decision_service.status_summary(db)


@router.post("/refresh", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def refresh(db: Session = Depends(get_db), user: User = Depends(require_manager)):
    """Recompute every recommendation and alert as of today (background job)."""
    return decision_service.request_refresh(db, user)


@router.post("/purchase-orders", response_model=CreatePOResult, status_code=status.HTTP_201_CREATED)
def create_purchase_orders(body: CreatePORequest, db: Session = Depends(get_db), user: User = Depends(require_manager)):
    """Turn selected reorder recommendations into DRAFT purchase orders, one per supplier."""
    return decision_service.create_purchase_orders(db, [(i.recommendation_id, i.quantity) for i in body.items], user)


@router.get("/{rec_id}", response_model=RecommendationRead)
def get_recommendation(rec_id: int, db: Session = Depends(get_db)):
    return decision_service.get_recommendation(db, rec_id)


@router.post("/{rec_id}/recalculate", response_model=RecalculateRead)
def recalculate(rec_id: int, body: RecalculateRequest, db: Session = Depends(get_db)):
    """The reorder formula with another service level. Nothing is saved."""
    return decision_service.recalculate(db, rec_id, body.service_level)


@router.post("/{rec_id}/dismiss", response_model=RecommendationRead)
def dismiss(rec_id: int, db: Session = Depends(get_db), user: User = Depends(require_manager)):
    return decision_service.dismiss(db, rec_id, user)
