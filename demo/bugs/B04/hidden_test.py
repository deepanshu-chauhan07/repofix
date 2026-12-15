from shop.inventory import Inventory


def test_item_exactly_at_threshold_is_low():
    inv = Inventory({"MUG-01": 5, "TEA-02": 6})
    assert inv.low_stock() == ["MUG-01"]


def test_custom_threshold_is_inclusive():
    inv = Inventory({"MUG-01": 2, "PLT-03": 3})
    assert inv.low_stock(threshold=2) == ["MUG-01"]
