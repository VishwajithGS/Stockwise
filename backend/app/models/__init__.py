"""Import every model here so Alembic and create_all see the full metadata."""

from app.models.analytics import AssociationRule, DailyStock, StoreDay
from app.models.app_settings import AppSettings
from app.models.backtest import BacktestForecast, BacktestResult, BacktestRun
from app.models.base import Base
from app.models.category import Category
from app.models.data_import_run import DataImportRun
from app.models.enums import (
    AlertSeverity,
    AlertType,
    BacktestStrategy,
    JobStatus,
    ModelRunKind,
    MovementReason,
    PurchaseOrderStatus,
    RecommendationStatus,
    RecommendationType,
    Role,
    SaleSource,
)
from app.models.forecast import Forecast, ForecastExplanation, ModelRun, ProductForecastStat
from app.models.job_run import JobRun
from app.models.lost_sale import LostSale
from app.models.decision import Alert, Recommendation
from app.models.onboarding import OnboardingUpload
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder, PurchaseOrderEvent, PurchaseOrderItem
from app.models.sale import HistoricalSale, Sale
from app.models.simulation_state import SimulationState
from app.models.stock_movement import StockMovement
from app.models.supplier import Supplier
from app.models.user import User

__all__ = [
    "Alert",
    "AlertSeverity",
    "AlertType",
    "AppSettings",
    "AssociationRule",
    "BacktestForecast",
    "BacktestResult",
    "BacktestRun",
    "BacktestStrategy",
    "Base",
    "Category",
    "DailyStock",
    "DataImportRun",
    "Forecast",
    "ForecastExplanation",
    "HistoricalSale",
    "JobRun",
    "JobStatus",
    "LostSale",
    "ModelRun",
    "ModelRunKind",
    "MovementReason",
    "OnboardingUpload",
    "Product",
    "ProductForecastStat",
    "PurchaseOrder",
    "PurchaseOrderEvent",
    "PurchaseOrderItem",
    "PurchaseOrderStatus",
    "Recommendation",
    "RecommendationStatus",
    "RecommendationType",
    "Role",
    "Sale",
    "SaleSource",
    "SimulationState",
    "StockMovement",
    "StoreDay",
    "Supplier",
    "User",
]
