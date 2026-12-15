"""Daily sales report. Days follow the store's local time zone."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from shop.orders import Order

STORE_TIMEZONE = "Asia/Kolkata"


def top_products(orders: list[Order], n: int = 3) -> list[str]:
    """Product names by revenue, highest first; ties are ordered by name."""
    revenue: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for o in orders:
        revenue[o.product] += o.total
    ranked = sorted(revenue.items(), key=lambda kv: (-kv[1], kv[0]))
    return [name for name, _ in ranked[:n]]


def daily_sales(orders: list[Order], tz: str = STORE_TIMEZONE) -> dict[date, Decimal]:
    zone = ZoneInfo(tz)
    totals: dict[date, Decimal] = defaultdict(lambda: Decimal("0"))
    for o in orders:
        day = o.created_at.astimezone(zone).date()
        totals[day] += o.total
    return dict(sorted(totals.items()))
