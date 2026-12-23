from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_manager
from app.core.db import get_db
from app.schemas.settings import CleaningReportRead, SettingsRead
from app.services import settings_service

router = APIRouter(tags=["settings"], dependencies=[Depends(require_manager)])


@router.get("/settings", response_model=SettingsRead)
def get_settings(db: Session = Depends(get_db)):
    return settings_service.get_settings(db)


@router.get("/data/cleaning-report", response_model=CleaningReportRead)
def get_cleaning_report(db: Session = Depends(get_db)):
    """The latest dataset cleaning report, with the synthetic values the seed used."""
    return settings_service.latest_cleaning_report(db)
