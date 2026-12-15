"""Money formatting and splitting."""

from decimal import ROUND_HALF_UP, Decimal

from shop.pricing import CENT


def format_price(amount: Decimal) -> str:
    """Rupee amounts with thousands separators, e.g. ₹1,234.50 and -₹5.00."""
    q = amount.quantize(CENT, rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    return f"{sign}₹{abs(q):,.2f}"


def split_payment(total: Decimal, parts: int) -> list[Decimal]:
    """Split a total into `parts` amounts that add up exactly; earlier parts take the extra cents."""
    if parts < 1:
        raise ValueError("parts must be at least 1")
    cents = int((total * 100).to_integral_value(rounding=ROUND_HALF_UP))
    base, extra = divmod(cents, parts)
    return [(Decimal(base + (1 if i < extra else 0)) / 100).quantize(CENT) for i in range(parts)]
