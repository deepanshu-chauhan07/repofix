from decimal import Decimal

from shop.loyalty import points_for


def test_only_full_tens_earn_points():
    assert points_for(Decimal("19.00")) == 1
    assert points_for(Decimal("9.50")) == 0
