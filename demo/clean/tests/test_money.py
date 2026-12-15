from decimal import Decimal

import pytest

from shop.money import format_price, split_payment


def test_format_small_price():
    assert format_price(Decimal("5")) == "₹5.00"


def test_format_negative_price():
    assert format_price(Decimal("-5")) == "-₹5.00"


def test_split_even():
    assert split_payment(Decimal("10.00"), 2) == [Decimal("5.00"), Decimal("5.00")]


def test_split_needs_parts():
    with pytest.raises(ValueError):
        split_payment(Decimal("10.00"), 0)


def test_split_into_three_even_parts():
    assert split_payment(Decimal("9.00"), 3) == [Decimal("3.00")] * 3
