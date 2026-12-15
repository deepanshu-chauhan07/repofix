"""CSV export of orders for the finance team's spreadsheet."""

import csv
import io
import json

from shop.orders import Order

HEADER = ["order_id", "product", "qty", "total"]


def orders_to_csv(orders: list[Order]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(HEADER)
    for o in orders:
        writer.writerow([o.order_id, o.product, o.qty, f"{o.total:.2f}"])
    return buf.getvalue()


def orders_to_json(orders: list[Order]) -> str:
    """JSON for the accounting system. Money is sent as text with two decimals, never as a float."""
    return json.dumps([
        {"order_id": o.order_id, "product": o.product, "qty": o.qty, "total": f"{o.total:.2f}"}
        for o in orders
    ])
