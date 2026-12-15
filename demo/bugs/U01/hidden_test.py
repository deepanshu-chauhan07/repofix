"""U01 has nothing to fix: the shop's core results must stay exactly as they are."""

from datetime import UTC, datetime
from decimal import Decimal

from shop.cart import Cart
from shop.inventory import Inventory
from shop.orders import Order
from shop.pricing import Product
from shop.reports import daily_sales
from shop.tax import tax_for


def test_core_results_unchanged():
    cart = Cart()
    cart.add(Product("PLT-03", "Plate", Decimal("8.00")), 2)
    assert cart.total() == Decimal("16.00")
    assert tax_for(Decimal("16.00")) == Decimal("1.60")
    assert Inventory({"MUG-01": 3, "TEA-02": 9}).low_stock() == ["MUG-01"]
    orders = [Order("D1", "Tea", 1, Decimal("5.00"), datetime(2026, 3, 1, 8, tzinfo=UTC))]
    assert list(daily_sales(orders).values()) == [Decimal("5.00")]
