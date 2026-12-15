"""Discount coupons."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from shop.pricing import percent_of


@dataclass(frozen=True)
class Coupon:
    code: str
    percent: Decimal
    expires: date  # last day the coupon can be used
    min_order: Decimal = Decimal("0")


def find_coupon(code: str, coupons: list[Coupon]) -> Coupon | None:
    """Customers type codes by hand, so case and surrounding spaces do not matter."""
    key = code.strip().upper()
    for coupon in coupons:
        if coupon.code.upper() == key:
            return coupon
    return None


def apply_coupon(total: Decimal, coupon: Coupon, today: date) -> Decimal:
    if today > coupon.expires:
        raise ValueError("this coupon has expired")
    if total < coupon.min_order:
        raise ValueError(f"orders under {coupon.min_order} cannot use this coupon")
    return total - percent_of(total, coupon.percent)
