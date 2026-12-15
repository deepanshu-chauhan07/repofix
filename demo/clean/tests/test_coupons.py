from datetime import date
from decimal import Decimal

import pytest

from shop.coupons import Coupon, apply_coupon, find_coupon

SAVE10 = Coupon("SAVE10", Decimal("10"), date(2026, 3, 31), Decimal("20"))


def test_find_coupon_exact_code():
    assert find_coupon("SAVE10", [SAVE10]) is SAVE10


def test_unknown_coupon():
    assert find_coupon("NOPE", [SAVE10]) is None


def test_apply_coupon():
    assert apply_coupon(Decimal("50.00"), SAVE10, date(2026, 3, 1)) == Decimal("45.00")


def test_expired_coupon():
    with pytest.raises(ValueError):
        apply_coupon(Decimal("50.00"), SAVE10, date(2026, 4, 2))


def test_minimum_order():
    with pytest.raises(ValueError):
        apply_coupon(Decimal("10.00"), SAVE10, date(2026, 3, 1))
