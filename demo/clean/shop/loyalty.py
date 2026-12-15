"""Loyalty points: 1 point for every full 10.00 spent; 100 points are worth 5.00."""

from dataclasses import dataclass
from decimal import Decimal

from shop.pricing import CENT

SPEND_PER_POINT = Decimal("10")
POINT_VALUE = Decimal("0.05")


def points_for(total: Decimal) -> int:
    if total < 0:
        raise ValueError("total cannot be negative")
    return int(total // SPEND_PER_POINT)


@dataclass
class Account:
    points: int = 0

    def earn(self, total: Decimal) -> int:
        earned = points_for(total)
        self.points += earned
        return earned

    def redeem(self, points: int) -> Decimal:
        """Spend points and return their value in money."""
        if points <= 0:
            raise ValueError("redeem a positive number of points")
        if points > self.points:
            raise ValueError(f"only {self.points} points available")
        self.points -= points
        return (POINT_VALUE * points).quantize(CENT)
