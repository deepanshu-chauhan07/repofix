from decimal import Decimal

from shop.pricing import Product
from shop.search import search_products

PRODUCTS = [
    Product("MUG-01", "Mug", Decimal("10")),
    Product("MUG-05", "Travel Mug", Decimal("15")),
    Product("TEA-02", "Tea", Decimal("5")),
]


def test_lower_case_query():
    assert [p.sku for p in search_products(PRODUCTS, "mug")] == ["MUG-01", "MUG-05"]


def test_upper_case_query():
    assert [p.sku for p in search_products(PRODUCTS, "TEA")] == ["TEA-02"]
