import csv
import io
from datetime import UTC, datetime
from decimal import Decimal

from shop.export import orders_to_csv
from shop.orders import Order


def test_product_name_with_comma_stays_one_field():
    orders = [Order("A7", "Pens, blue", 3, Decimal("4.50"), datetime(2026, 3, 1, 12, tzinfo=UTC))]
    rows = list(csv.reader(io.StringIO(orders_to_csv(orders))))
    assert rows[1] == ["A7", "Pens, blue", "3", "4.50"]


def test_product_name_with_quote():
    orders = [Order("A8", 'Poster "Sunset"', 1, Decimal("9"), datetime(2026, 3, 1, 12, tzinfo=UTC))]
    rows = list(csv.reader(io.StringIO(orders_to_csv(orders))))
    assert rows[1][1] == 'Poster "Sunset"'
