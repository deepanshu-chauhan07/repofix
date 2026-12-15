from datetime import UTC, date, datetime
from decimal import Decimal

from shop.orders import Order
from shop.reports import daily_sales


def test_late_evening_order_counts_on_local_day():
    # 20:00 UTC on 1 March is 01:30 on 2 March in the store's time zone (Asia/Kolkata)
    orders = [Order("A9", "Mug", 1, Decimal("10"), datetime(2026, 3, 1, 20, tzinfo=UTC))]
    assert daily_sales(orders) == {date(2026, 3, 2): Decimal("10")}


def test_other_timezone_argument_is_respected():
    orders = [Order("B1", "Tea", 1, Decimal("5"), datetime(2026, 3, 1, 2, tzinfo=UTC))]
    assert daily_sales(orders, tz="America/New_York") == {date(2026, 2, 28): Decimal("5")}
