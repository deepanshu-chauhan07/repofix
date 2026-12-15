from decimal import Decimal

from shop.units import kg_to_lb


def test_ten_kg_in_pounds():
    assert kg_to_lb(Decimal("10")) == Decimal("22.05")


def test_one_kg_in_pounds():
    assert kg_to_lb(Decimal("1")) == Decimal("2.20")
