"""Stock levels and the low-stock report used by the warehouse team."""

from dataclasses import dataclass, field

DEFAULT_THRESHOLD = 5


@dataclass
class Inventory:
    stock: dict[str, int] = field(default_factory=dict)

    def receive(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("quantity must be positive")
        self.stock[sku] = self.stock.get(sku, 0) + qty

    def ship(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("quantity must be positive")
        available = self.stock.get(sku, 0)
        if qty > available:
            raise ValueError(f"only {available} of {sku} in stock")
        self.stock[sku] = available - qty

    def low_stock(self, threshold: int = DEFAULT_THRESHOLD) -> list[str]:
        """SKUs at or below the threshold, sorted, so they can be reordered."""
        return sorted(sku for sku, qty in self.stock.items() if qty <= threshold)
