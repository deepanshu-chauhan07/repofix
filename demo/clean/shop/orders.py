"""Orders placed by customers."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class Order:
    order_id: str
    product: str
    qty: int
    total: Decimal
    created_at: datetime  # timezone-aware, stored in UTC
    delivered_on: date | None = None
