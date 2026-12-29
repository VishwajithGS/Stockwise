from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_manager
from app.core.db import get_db
from app.schemas.decision import WhatIfDefaults, WhatIfRequest, WhatIfResult
from app.services import whatif_service

router = APIRouter(prefix="/what-if", tags=["what-if"], dependencies=[Depends(require_manager)])


@router.get("/defaults", response_model=WhatIfDefaults)
def defaults(product_id: int, db: Session = Depends(get_db)):
    """Starting values for the simulator form: today's stock, costs and suggested quantities."""
    return whatif_service.defaults(db, product_id)


@router.post("", response_model=WhatIfResult)
def run(body: WhatIfRequest, db: Session = Depends(get_db)):
    """Monte Carlo comparison of up to 4 order quantities plus the newsvendor quantity
    (2,000 seeded demand paths; runs in the request, a few milliseconds)."""
    return whatif_service.run(db, body)
