from datetime import UTC, date, datetime
from decimal import Decimal

from shop.orders import Order
from shop.returns import can_return


def _order(delivered_on):
    return Order("R1", "Mug", 1, Decimal("10"), datetime(2026, 3, 1, 10, tzinfo=UTC), delivered_on)


def test_recent_delivery_can_be_returned():
    assert can_return(_order(date(2026, 3, 1)), date(2026, 3, 15))


def test_old_delivery_cannot_be_returned():
    assert not can_return(_order(date(2026, 3, 1)), date(2026, 4, 20))


def test_undelivered_cannot_be_returned():
    assert not can_return(_order(None), date(2026, 3, 5))
