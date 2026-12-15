"""Unit conversion for courier labels."""

from decimal import ROUND_HALF_UP, Decimal

from shop.pricing import CENT

LB_PER_KG = Decimal("2.20462")


def kg_to_lb(kg: Decimal) -> Decimal:
    if kg < 0:
        raise ValueError("weight cannot be negative")
    return (kg * LB_PER_KG).quantize(CENT, rounding=ROUND_HALF_UP)
