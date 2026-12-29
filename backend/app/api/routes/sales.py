from datetime import date

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_manager
from app.core.config import settings
from app.core.db import get_db
from app.core.errors import BadRequestError
from app.models.enums import SaleSource
from app.models.user import User
from app.schemas.common import PageParams
from app.schemas.sale import ImportReport, ImportResult, ManualSaleCreate, ManualSaleResult, SalesPage
from app.services import sale_service, sales_import_service

router = APIRouter(prefix="/sales", tags=["sales"])


@router.get("", response_model=SalesPage, dependencies=[Depends(get_current_user)])
def list_sales(
    date_from: date | None = None,
    date_to: date | None = None,
    product_id: int | None = None,
    source: SaleSource | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Sales up to the end of simulated today, newest first, with totals in the business currency."""
    return sale_service.list_sales(
        db,
        date_from=date_from,
        date_to=date_to,
        product_id=product_id,
        source=source,
        params=PageParams(page=page, page_size=page_size),
    )


@router.post("", response_model=ManualSaleResult, status_code=status.HTTP_201_CREATED)
def record_sale(
    data: ManualSaleCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """Record a sale now (any role). All lines or none: 409 if stock is short."""
    return sale_service.record_manual_sale(db, data, user)


async def _read_upload(file: UploadFile) -> bytes:
    content = await file.read(settings.IMPORT_MAX_BYTES + 1)
    if not content:
        raise BadRequestError("The file is empty.", code="empty_file")
    return content


@router.post("/import/preview", response_model=ImportReport, dependencies=[Depends(require_manager)])
async def preview_import(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Check a CSV of sales without changing anything."""
    return sales_import_service.preview(db, await _read_upload(file))


@router.post("/import/confirm", response_model=ImportResult, status_code=status.HTTP_201_CREATED)
async def confirm_import(
    file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require_manager)
):
    """Import the valid rows of a CSV (re-checked); skipped rows are reported."""
    return sales_import_service.confirm(db, await _read_upload(file), user)
