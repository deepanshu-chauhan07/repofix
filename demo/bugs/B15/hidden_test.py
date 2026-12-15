from shop.search import paginate


def test_first_page_starts_at_first_item():
    items = list(range(1, 26))
    assert paginate(items, 1) == list(range(1, 11))
    assert paginate(items, 3) == [21, 22, 23, 24, 25]
