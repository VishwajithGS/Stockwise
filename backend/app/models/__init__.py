"""Import every model here so Alembic and create_all see the full metadata."""

from app.models.base import Base
from app.models.category import Category
from app.models.enums import MovementReason, Role
from app.models.product import Product
from app.models.simulation_state import SimulationState
from app.models.stock_movement import StockMovement
from app.models.supplier import Supplier
from app.models.user import User

__all__ = [
    "Base",
    "Category",
    "MovementReason",
    "Product",
    "Role",
    "SimulationState",
    "StockMovement",
    "Supplier",
    "User",
]
