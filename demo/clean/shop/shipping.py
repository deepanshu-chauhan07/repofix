"""Shipping cost by parcel weight, with free shipping on larger orders."""

from decimal import Decimal

FREE_SHIPPING_THRESHOLD = Decimal("50.00")

# (maximum weight in kg, price), lightest tier first
RATES = [
    (Decimal("1"), Decimal("4.99")),
    (Decimal("5"), Decimal("8.99")),
    (Decimal("20"), Decimal("14.99")),
]


def shipping_cost(weight_kg: Decimal, order_total: Decimal) -> Decimal:
    if weight_kg <= 0:
        raise ValueError("weight must be positive")
    if order_total >= FREE_SHIPPING_THRESHOLD:
        return Decimal("0.00")
    for max_kg, price in RATES:
        if weight_kg <= max_kg:
            return price
    raise ValueError("parcels over 20 kg need a freight quote")
