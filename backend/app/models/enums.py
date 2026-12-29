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


class ModelRunKind(str, enum.Enum):
    TRAINING = "TRAINING"  # a model trained in the app, as of a simulated date
    EVALUATION = "EVALUATION"  # an offline evaluation report (python -m app.ml.evaluate)


class JobStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class RecommendationType(str, enum.Enum):
    REORDER = "REORDER"
    STOCKOUT_RISK = "STOCKOUT_RISK"
    DEAD_STOCK = "DEAD_STOCK"


class RecommendationStatus(str, enum.Enum):
    OPEN = "OPEN"  # current suggestion, replaced by the next decisions run
    ACCEPTED = "ACCEPTED"  # turned into a purchase order (reorders) or acted on
    DISMISSED = "DISMISSED"


class AlertType(str, enum.Enum):
    STOCKOUT_RISK = "STOCKOUT_RISK"
    REORDER_NOW = "REORDER_NOW"
    DEAD_STOCK = "DEAD_STOCK"
    OVERDUE_DELIVERY = "OVERDUE_DELIVERY"


class AlertSeverity(str, enum.Enum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"


class BacktestStrategy(str, enum.Enum):
    FIXED_THRESHOLD = "FIXED_THRESHOLD"
    MA_ORDER_UP_TO = "MA_ORDER_UP_TO"
    ML_ORDER_UP_TO = "ML_ORDER_UP_TO"


class ClockMode(str, enum.Enum):
    SIMULATION = "SIMULATION"
    LIVE = "LIVE"
