from decimal import Decimal

import pytest

from shop.units import kg_to_lb


def test_zero():
    assert kg_to_lb(Decimal("0")) == Decimal("0.00")


def test_negative_rejected():
    with pytest.raises(ValueError):
        kg_to_lb(Decimal("-1"))
