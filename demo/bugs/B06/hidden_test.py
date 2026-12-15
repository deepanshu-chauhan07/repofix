from decimal import Decimal

from shop.shipping import shipping_cost


def test_light_parcel_pays_lowest_rate():
    assert shipping_cost(Decimal("0.3"), Decimal("12.00")) == Decimal("4.99")


def test_medium_parcel_rate():
    assert shipping_cost(Decimal("3"), Decimal("20.00")) == Decimal("8.99")
