from decimal import Decimal

import pytest

from shop.shipping import shipping_cost


def test_free_shipping_on_large_orders():
    assert shipping_cost(Decimal("3"), Decimal("60.00")) == Decimal("0.00")


def test_heavy_parcel_rate():
    assert shipping_cost(Decimal("15"), Decimal("20.00")) == Decimal("14.99")


def test_too_heavy_needs_quote():
    with pytest.raises(ValueError):
        shipping_cost(Decimal("25"), Decimal("20.00"))


def test_weight_must_be_positive():
    with pytest.raises(ValueError):
        shipping_cost(Decimal("0"), Decimal("20.00"))
