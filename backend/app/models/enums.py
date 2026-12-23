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


class SaleSource(str, enum.Enum):
    IMPORTED = "IMPORTED"  # from the Online Retail II dataset or a CSV import
    MANUAL = "MANUAL"  # recorded by a user in the app
    SIMULATED = "SIMULATED"  # created by the daily replay engine


class PurchaseOrderStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    ORDERED = "ORDERED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class JobStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
