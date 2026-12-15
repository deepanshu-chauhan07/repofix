from datetime import date
from decimal import Decimal

from shop.coupons import Coupon, apply_coupon

SPRING = Coupon("SPRING", Decimal("10"), date(2026, 3, 31))


def test_coupon_valid_on_its_last_day():
    assert apply_coupon(Decimal("40.00"), SPRING, date(2026, 3, 31)) == Decimal("36.00")
