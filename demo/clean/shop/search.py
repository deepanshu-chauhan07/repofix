"""Product search and paging for the storefront."""

from shop.pricing import Product


def search_products(products: list[Product], query: str) -> list[Product]:
    """Case-insensitive match on the product name, sorted by name."""
    q = query.strip().lower()
    if not q:
        return []
    return sorted((p for p in products if q in p.name.lower()), key=lambda p: p.name)


def paginate(items: list, page: int, per_page: int = 10) -> list:
    """Pages are numbered from 1."""
    if page < 1 or per_page < 1:
        raise ValueError("page and per_page must be at least 1")
    start = (page - 1) * per_page
    return items[start:start + per_page]
