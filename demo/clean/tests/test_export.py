from datetime import UTC, datetime
from decimal import Decimal

from shop.export import orders_to_csv
from shop.orders import Order


def test_csv_export():
    orders = [Order("A1", "Mug", 2, Decimal("16"), datetime(2026, 3, 1, 12, tzinfo=UTC))]
    assert orders_to_csv(orders) == "order_id,product,qty,total\nA1,Mug,2,16.00\n"


def test_json_export_fields():
    import json

    from shop.export import orders_to_json
    orders = [Order("A1", "Mug", 2, Decimal("16"), datetime(2026, 3, 1, 12, tzinfo=UTC))]
    data = json.loads(orders_to_json(orders))
    assert [(d["order_id"], d["product"], d["qty"]) for d in data] == [("A1", "Mug", 2)]
