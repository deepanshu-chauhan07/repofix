from datetime import UTC, datetime
from decimal import Decimal

from shop.orders import Order
from shop.reports import top_products


def _o(i, product, total):
    return Order(f"T{i}", product, 1, Decimal(total), datetime(2026, 3, 1, 10, tzinfo=UTC))


def test_returns_exactly_n_products():
    orders = [_o(1, "Mug", "50"), _o(2, "Tea", "40"), _o(3, "Plate", "30"), _o(4, "Bowl", "20"), _o(5, "Spoon", "10")]
    assert top_products(orders, 3) == ["Mug", "Tea", "Plate"]
    assert top_products(orders, 1) == ["Mug"]
