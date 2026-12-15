from decimal import Decimal

import pytest

from shop.pricing import Product
from shop.search import paginate, search_products

PRODUCTS = [
    Product("MUG-01", "Mug", Decimal("10")),
    Product("MUG-05", "Travel Mug", Decimal("15")),
    Product("TEA-02", "Tea", Decimal("5")),
]


def test_search_matches_name():
    assert [p.sku for p in search_products(PRODUCTS, "Mug")] == ["MUG-01", "MUG-05"]


def test_empty_query():
    assert search_products(PRODUCTS, "  ") == []


def test_paginate_invalid_page():
    with pytest.raises(ValueError):
        paginate([1, 2, 3], 0)


def test_paginate_empty():
    assert paginate([], 1) == []
