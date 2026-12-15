import json
from datetime import UTC, datetime
from decimal import Decimal

from shop.export import orders_to_json
from shop.orders import Order


def test_json_total_is_text_with_two_decimals():
    orders = [Order("A9", "Tea", 1, Decimal("4.50"), datetime(2026, 3, 1, 12, tzinfo=UTC))]
    assert json.loads(orders_to_json(orders))[0]["total"] == "4.50"
