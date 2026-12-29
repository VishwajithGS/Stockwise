"""Onboarding (live mode): import suppliers, products and sales history from CSV or
Excel files, check data readiness and evaluate the strategies on the business's
own history. Imports: managers. Evaluate: owner. Each import step receives the
file again (multipart `file`) with its options as a JSON string (`options`)."""

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.deps import require_manager, require_owner
from app.core.db import get_db
from app.core.errors import BadRequestError
from app.data.onboarding.fields import Kind
from app.models.user import User
from app.schemas.common import PageParams
from app.schemas.onboarding import (
    EvaluateRequest,
    EvaluateStarted,
    ImportOptions,
    ImportResult,
    InspectResult,
    OnboardingStatus,
    PreviewResult,
    ReadinessRead,
    SalesImportStarted,
    TemplateList,
    UploadRead,
)
from app.services import onboarding_service, readiness_service

router = APIRouter(prefix="/onboarding", tags=["onboarding"])

ImportKindPath = Literal["suppliers", "products", "sales"]


def _content(file: UploadFile, kind: Kind) -> bytes:
    max_bytes, _ = onboarding_service.limits(kind)
    content = file.file.read(max_bytes + 1)
    if not content:
        raise BadRequestError("The file is empty.", code="empty_file")
    return content


def _options(raw: str | None) -> ImportOptions:
    try:
        return ImportOptions.model_validate_json(raw or "{}")
    except ValidationError as exc:
        raise BadRequestError("The import options are not valid.", code="invalid_options",
                              details={"errors": exc.errors(include_url=False, include_context=False)}) from exc


@router.get("/status", response_model=OnboardingStatus, dependencies=[Depends(require_manager)])
def get_status(db: Session = Depends(get_db)):
    """Each wizard step's state, worked out from the data."""
    return onboarding_service.status(db)


@router.get("/templates", response_model=TemplateList, dependencies=[Depends(require_manager)])
def get_templates():
    """Example CSV files (suppliers, products, sales long and wide)."""
    return {"items": onboarding_service.template_files()}


@router.get("/readiness", response_model=ReadinessRead, dependencies=[Depends(require_manager)])
def get_readiness(
    readiness: Literal["none", "short", "basic", "seasonal"] | None = None,
    search: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """How much sales history each active product has, and what its forecasts will use."""
    onboarding_service.require_live(db)
    return readiness_service.readiness(db, readiness_filter=readiness, search=search,
                                       params=PageParams(page=page, page_size=page_size))


@router.post("/evaluate", response_model=EvaluateStarted, status_code=status.HTTP_202_ACCEPTED)
def evaluate(body: EvaluateRequest, db: Session = Depends(get_db), user: User = Depends(require_owner)):
    """Backtest the three ordering strategies on the business's own sales history (a background job)."""
    return onboarding_service.evaluate(db, user, body.retrain_every_days)


@router.get("/uploads/{upload_id}", response_model=UploadRead, dependencies=[Depends(require_manager)])
def get_upload(upload_id: int, db: Session = Depends(get_db)):
    return onboarding_service.get_upload(db, upload_id)


@router.post("/{kind}/inspect", response_model=InspectResult, dependencies=[Depends(require_manager)])
def inspect(kind: ImportKindPath, file: UploadFile = File(...), sheet: str | None = Form(None),
            db: Session = Depends(get_db)):
    """Read the file: its columns, the first rows and the suggested column mapping. Writes nothing."""
    k = Kind(kind)
    return onboarding_service.inspect(db, k, _content(file, k), file.filename, sheet or None)


@router.post("/{kind}/preview", response_model=PreviewResult, dependencies=[Depends(require_manager)])
def preview(kind: ImportKindPath, file: UploadFile = File(...), options: str | None = Form(None),
            db: Session = Depends(get_db)):
    """The rows as they would be imported, with errors, skips and warnings. Writes nothing."""
    k = Kind(kind)
    return onboarding_service.preview(db, k, _content(file, k), file.filename, _options(options))


@router.post("/sales/confirm", response_model=SalesImportStarted, status_code=status.HTTP_202_ACCEPTED)
def confirm_sales(file: UploadFile = File(...), options: str | None = Form(None), db: Session = Depends(get_db),
                  user: User = Depends(require_manager)):
    """Check the sales history again and queue the job that imports it (all lines or none)."""
    upload, job = onboarding_service.start_sales_import(db, _content(file, Kind.SALES), file.filename,
                                                        _options(options), user)
    return {"upload_id": upload.id, "job": job,
            "message": "The sales history is being imported. Follow the job's progress."}


@router.post("/{kind}/confirm", response_model=ImportResult, status_code=status.HTTP_201_CREATED)
def confirm(kind: Literal["suppliers", "products"], file: UploadFile = File(...), options: str | None = Form(None),
            db: Session = Depends(get_db), user: User = Depends(require_manager)):
    """Check again and import the valid rows, all at once (a failure imports nothing)."""
    k = Kind(kind)
    return onboarding_service.confirm(db, k, _content(file, k), file.filename, _options(options), user)
