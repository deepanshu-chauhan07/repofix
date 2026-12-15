from datetime import date
from decimal import Decimal

from shop.coupons import Coupon, find_coupon

SAVE10 = Coupon("SAVE10", Decimal("10"), date(2026, 3, 31))


def test_lower_case_code_with_spaces():
    assert find_coupon(" save10 ", [SAVE10]) is SAVE10


def test_mixed_case_code():
    assert find_coupon("Save10", [SAVE10]) is SAVE10
