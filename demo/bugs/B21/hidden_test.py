from decimal import Decimal

from shop.cart import Cart
from shop.pricing import Product

PLATE = Product("PLT-03", "Plate", Decimal("8"))
BOWL = Product("BWL-04", "Bowl", Decimal("6"))


def test_item_count_counts_quantities():
    cart = Cart()
    cart.add(PLATE, 3)
    cart.add(BOWL, 1)
    assert cart.item_count() == 4
