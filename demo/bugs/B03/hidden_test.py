from decimal import Decimal

from shop.tax import tax_for


def test_half_cent_rounds_up():
    assert tax_for(Decimal("26.75")) == Decimal("2.68")


def test_small_half_cent_rounds_up():
    assert tax_for(Decimal("1.25")) == Decimal("0.13")
