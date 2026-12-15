from decimal import Decimal

import pytest

from shop.tax import tax_for, total_with_tax


def test_tax_simple():
    assert tax_for(Decimal("20.00")) == Decimal("2.00")


def test_total_with_tax():
    assert total_with_tax(Decimal("19.99")) == Decimal("21.99")


def test_negative_amount_rejected():
    with pytest.raises(ValueError):
        tax_for(Decimal("-1"))


def test_zero_amount():
    assert tax_for(Decimal("0")) == Decimal("0.00")
