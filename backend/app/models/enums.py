import enum


class Role(str, enum.Enum):
    OWNER = "OWNER"
    INVENTORY_MANAGER = "INVENTORY_MANAGER"
    SALES_STAFF = "SALES_STAFF"


class MovementReason(str, enum.Enum):
    SALE = "SALE"
    DELIVERY = "DELIVERY"
    ADJUSTMENT = "ADJUSTMENT"
    INITIAL = "INITIAL"
