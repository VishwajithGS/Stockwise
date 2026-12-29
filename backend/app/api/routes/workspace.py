from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import require_manager, require_owner
from app.core.db import get_db
from app.models.user import User
from app.schemas.workspace import (
    BusinessSettings,
    LiveSetupRequest,
    ResetRequest,
    WorkspaceAction,
    WorkspaceOptions,
    WorkspaceRead,
)
from app.services import workspace_service

router = APIRouter(prefix="/workspace", tags=["workspace"])


@router.get("", response_model=WorkspaceRead, dependencies=[Depends(require_manager)])
def get_workspace(db: Session = Depends(get_db)):
    """Mode (SIMULATION / LIVE), live setup progress, business settings and data counts."""
    return workspace_service.status(db)


@router.get("/options", response_model=WorkspaceOptions, dependencies=[Depends(require_manager)])
def get_options():
    """Time zones, holiday countries and common currencies for the settings form."""
    return workspace_service.options()


@router.post("/live-setup", response_model=WorkspaceAction)
def start_live_setup(data: LiveSetupRequest, db: Session = Depends(get_db), user: User = Depends(require_owner)):
    """Switch to live mode (OWNER, type "LIVE"). One-way: deletes all simulation business
    data, keeps users, and starts live setup (imports, readiness, evaluation)."""
    ws = workspace_service.start_live_setup(db, user, data.confirm, data.settings, data.deactivate_demo_users)
    return {"workspace": ws, "job": None,
            "message": "Live setup started. Import your suppliers, products and sales history next."}


@router.put("/settings", response_model=WorkspaceRead)
def update_settings(data: BusinessSettings, db: Session = Depends(get_db), user: User = Depends(require_owner)):
    """Change the live business settings (OWNER). Changing the currency does not convert stored amounts."""
    return workspace_service.update_settings(db, data)


@router.post("/go-live", response_model=WorkspaceAction, status_code=status.HTTP_202_ACCEPTED)
def go_live(db: Session = Depends(get_db), user: User = Depends(require_owner)):
    """Finish live setup (OWNER): choose forecast products, start the nightly refresh,
    and run the first refresh now (a background job)."""
    ws, job = workspace_service.go_live(db, user)
    return {"workspace": ws, "job": job,
            "message": "StockWise is live. Forecasts and recommendations are being prepared."}


@router.post("/reset", response_model=WorkspaceAction, status_code=status.HTTP_202_ACCEPTED)
def full_reset(data: ResetRequest, db: Session = Depends(get_db), user: User = Depends(require_owner)):
    """Full reset back to simulation (OWNER, type "RESET"): deletes all business data,
    keeps users, and reloads the dataset in a background job when its files exist."""
    ws, job = workspace_service.full_reset(db, user, data.confirm, data.reload_dataset)
    if job is not None:
        message = "Reset done. The simulation dataset is loading in the background."
    elif data.reload_dataset:
        message = ("Reset done. The dataset files are not on this server: run "
                   "`python -m app.data.prepare` and `python -m app.data.seed --reset` to load the simulation.")
    else:
        message = "Reset done. The simulation is empty."
    return {"workspace": ws, "job": job, "message": message}
