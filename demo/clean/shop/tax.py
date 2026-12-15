"""Sales tax. Amounts are rounded half up to the cent, as the tax office requires."""

from decimal import ROUND_HALF_UP, Decimal

DEFAULT_RATE = Decimal("0.10")


def tax_for(amount: Decimal, rate: Decimal = DEFAULT_RATE) -> Decimal:
    if amount < 0:
        raise ValueError("amount cannot be negative")
    return (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def total_with_tax(amount: Decimal, rate: Decimal = DEFAULT_RATE) -> Decimal:
    return amount + tax_for(amount, rate)
