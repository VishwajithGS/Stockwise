"""Import every model here so Alembic and create_all see the full metadata."""

from app.models.app_settings import AppSettings
from app.models.base import Base
from app.models.category import Category
from app.models.data_import_run import DataImportRun
from app.models.enums import MovementReason, Role, SaleSource
from app.models.product import Product
from app.models.sale import HistoricalSale, Sale
from app.models.simulation_state import SimulationState
from app.models.stock_movement import StockMovement
from app.models.supplier import Supplier
from app.models.user import User

__all__ = [
    "AppSettings",
    "Base",
    "Category",
    "DataImportRun",
    "HistoricalSale",
    "MovementReason",
    "Product",
    "Role",
    "Sale",
    "SaleSource",
    "SimulationState",
    "StockMovement",
    "Supplier",
    "User",
]
