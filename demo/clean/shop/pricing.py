"""Products and promotions."""

from dataclasses import dataclass
from decimal import Decimal

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    price: Decimal


# Percentage off per product, e.g. a seasonal promotion. Keyed by SKU.
PROMOTIONS: dict[str, Decimal] = {
    "MUG-01": Decimal("20"),
    "TEA-02": Decimal("10"),
}


def promotion_percent(sku: str) -> Decimal:
    return PROMOTIONS.get(sku, Decimal("0"))


def percent_of(amount: Decimal, percent: Decimal) -> Decimal:
    return (amount * percent / Decimal("100")).quantize(CENT)
