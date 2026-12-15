"""Shopping cart: lines, bundles and totals.

A bundle is a set of lines sold together. Bundle lines get the bundle discount instead of
their own product promotion, so a customer never gets both on the same item.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from shop.pricing import Product, percent_of, promotion_percent

BUNDLE_DISCOUNT_PERCENT = Decimal("10")


@dataclass
class CartLine:
    product: Product
    qty: int
    bundle_id: str | None = None

    @property
    def is_bundle(self) -> bool:
        return self.bundle_id is not None

    @property
    def amount(self) -> Decimal:
        return self.product.price * self.qty

    def discount(self) -> Decimal:
        """The product's own promotion for this line."""
        return percent_of(self.amount, promotion_percent(self.product.sku))


@dataclass
class Cart:
    lines: list[CartLine] = field(default_factory=list)

    def add(self, product: Product, qty: int = 1, bundle_id: str | None = None) -> None:
        if qty <= 0:
            raise ValueError("quantity must be positive")
        self.lines.append(CartLine(product, qty, bundle_id))

    def item_count(self) -> int:
        """Number of items, counting quantities (shown on the cart badge)."""
        return sum(line.qty for line in self.lines)

    def subtotal(self) -> Decimal:
        return sum((line.amount for line in self.lines), Decimal("0"))

    def bundle_discount(self) -> Decimal:
        bundle_amount = sum((line.amount for line in self.lines if line.is_bundle), Decimal("0"))
        return percent_of(bundle_amount, BUNDLE_DISCOUNT_PERCENT)

    def total(self) -> Decimal:
        total = self.subtotal()
        for line in self.lines:
            if not line.is_bundle:
                total -= line.discount()
        return total - self.bundle_discount()
