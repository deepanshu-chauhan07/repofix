from datetime import UTC, date, datetime
from decimal import Decimal

from shop.orders import Order
from shop.returns import can_return


def test_window_counts_from_delivery():
    order = Order("R7", "Mug", 1, Decimal("10"), datetime(2026, 3, 1, 9, tzinfo=UTC), date(2026, 3, 20))
    assert can_return(order, date(2026, 4, 15))
    assert not can_return(order, date(2026, 4, 25))
