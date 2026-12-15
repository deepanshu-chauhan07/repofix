from decimal import Decimal

from shop.money import format_price


def test_thousands_separator():
    assert format_price(Decimal("12500")) == "₹12,500.00"
    assert format_price(Decimal("-1234.5")) == "-₹1,234.50"
