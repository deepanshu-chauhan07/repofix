from decimal import Decimal

from shop.money import split_payment


def test_parts_add_up_to_total():
    parts = split_payment(Decimal("10.00"), 3)
    assert sum(parts) == Decimal("10.00")
    assert parts == [Decimal("3.34"), Decimal("3.33"), Decimal("3.33")]
