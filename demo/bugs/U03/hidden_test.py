"""U03 works as designed: promotions bring 25.00 down to 20.50, and that must stay."""

from decimal import Decimal

from shop.cart import Cart
from shop.pricing import Product


def test_reported_cart_total_is_correct():
    cart = Cart()
    cart.add(Product("MUG-01", "Mug", Decimal("10.00")), 2)
    cart.add(Product("TEA-02", "Tea", Decimal("5.00")), 1)
    assert cart.subtotal() == Decimal("25.00")
    assert cart.total() == Decimal("20.50")
