from decimal import Decimal

import pytest

from shop.cart import Cart
from shop.pricing import Product

MUG = Product("MUG-01", "Mug", Decimal("10.00"))       # 20% promotion
PLATE = Product("PLT-03", "Plate", Decimal("8.00"))    # no promotion
BOWL = Product("BWL-04", "Bowl", Decimal("12.00"))     # no promotion


def test_subtotal():
    cart = Cart()
    cart.add(PLATE, 2)
    cart.add(BOWL, 1)
    assert cart.subtotal() == Decimal("28.00")


def test_promotion_applies_to_regular_line():
    cart = Cart()
    cart.add(MUG, 2)
    assert cart.total() == Decimal("16.00")


def test_bundle_gets_bundle_discount():
    cart = Cart()
    cart.add(PLATE, 1, bundle_id="dinner")
    cart.add(BOWL, 1, bundle_id="dinner")
    assert cart.bundle_discount() == Decimal("2.00")
    assert cart.total() == Decimal("18.00")


def test_rejects_zero_quantity():
    with pytest.raises(ValueError):
        Cart().add(PLATE, 0)


def test_item_count_single_quantities():
    cart = Cart()
    cart.add(PLATE, 1)
    cart.add(BOWL, 1)
    assert cart.item_count() == 2
