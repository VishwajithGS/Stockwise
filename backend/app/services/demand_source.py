"""Customer demand history: the one place that decides where it is read from.

SIMULATION mode: historical_sales, the dataset's real customer demand. The replay
    reveals it day by day; it is not limited by our simulated stock.
LIVE mode: sales, what the business recorded: its imported history (source
    IMPORTED) plus every sale recorded since. There is no hidden future here, and
    no replay, so unmet demand is unknown: sales stand in for demand (the same
    limitation the dataset has).

Every reader writes its SQL against the placeholder {demand} (columns id,
product_id, quantity, unit_price, invoice_no, sold_at) and keeps its own date
cutoff. Day grouping uses :tz (the business time zone; UTC in simulation), see
params().
"""

from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import TextClause

from app.core import business
from app.services import clock_service

SIMULATION_RELATION = "historical_sales"
LIVE_RELATION = "(SELECT id, product_id, quantity, unit_price, invoice_no, sold_at FROM sales)"
PLACEHOLDER = "{demand}"


def relation(db: Session) -> str:
    return LIVE_RELATION if clock_service.is_live(db) else SIMULATION_RELATION


def sql(db: Session, template: str) -> TextClause:
    """The template with {demand} replaced by this mode's demand table."""
    if PLACEHOLDER not in template:
        raise ValueError("Demand SQL must read from {demand}.")
    return text(template.replace(PLACEHOLDER, relation(db)))


def params(**values) -> dict:
    """Bind parameters plus :tz, the zone days are grouped in."""
    return {"tz": business.tz_name(), **values}


def describe(db: Session) -> str:
    """Plain words for responses and job results."""
    if clock_service.is_live(db):
        return "the sales the business recorded (imported history plus sales since)"
    return "the dataset's customer demand (historical_sales)"
