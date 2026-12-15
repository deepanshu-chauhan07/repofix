from datetime import UTC, date, datetime
from decimal import Decimal

from shop.orders import Order
from shop.reports import daily_sales


def test_daily_sales_groups_by_day():
    orders = [
        Order("A1", "Mug", 1, Decimal("10"), datetime(2026, 3, 1, 6, tzinfo=UTC)),
        Order("A2", "Tea", 1, Decimal("5"), datetime(2026, 3, 1, 9, tzinfo=UTC)),
        Order("A3", "Mug", 1, Decimal("10"), datetime(2026, 3, 2, 7, tzinfo=UTC)),
    ]
    assert daily_sales(orders) == {date(2026, 3, 1): Decimal("15"), date(2026, 3, 2): Decimal("10")}


def test_top_products_when_few_products():
    orders = [
        Order("A1", "Mug", 1, Decimal("10"), datetime(2026, 3, 1, 6, tzinfo=UTC)),
        Order("A2", "Tea", 1, Decimal("5"), datetime(2026, 3, 1, 9, tzinfo=UTC)),
    ]
    from shop.reports import top_products
    assert top_products(orders, 3) == ["Mug", "Tea"]
