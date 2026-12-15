from decimal import Decimal

from shop.cart import Cart
from shop.pricing import Product

MUG = Product("MUG-01", "Mug", Decimal("10.00"))      # has a 20% promotion
PLATE = Product("PLT-03", "Plate", Decimal("8.00"))


def test_promoted_item_in_bundle_gets_only_bundle_discount():
    cart = Cart()
    cart.add(MUG, 1, bundle_id="breakfast")
    cart.add(PLATE, 1, bundle_id="breakfast")
    assert cart.total() == Decimal("16.20")


def test_mixed_cart_regular_promo_and_bundle():
    cart = Cart()
    cart.add(MUG, 1)
    cart.add(MUG, 1, bundle_id="b")
    assert cart.total() == Decimal("17.00")
