from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.schemas.common import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "Database unavailable"}},
)
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception:
        database = "unavailable"
    body = HealthResponse(
        status="ok" if database == "ok" else "degraded",
        database=database,
        app=settings.APP_NAME,
        version=settings.APP_VERSION,
    )
    return JSONResponse(status_code=200 if database == "ok" else 503, content=body.model_dump())
