import pytest

from shop.inventory import Inventory


def test_receive_and_ship():
    inv = Inventory()
    inv.receive("MUG-01", 10)
    inv.ship("MUG-01", 3)
    assert inv.stock["MUG-01"] == 7


def test_cannot_ship_more_than_stock():
    inv = Inventory({"MUG-01": 2})
    with pytest.raises(ValueError):
        inv.ship("MUG-01", 3)


def test_low_stock_report():
    inv = Inventory({"MUG-01": 2, "TEA-02": 40, "PLT-03": 1})
    assert inv.low_stock() == ["MUG-01", "PLT-03"]


def test_ship_rejects_zero():
    with pytest.raises(ValueError):
        Inventory({"MUG-01": 2}).ship("MUG-01", 0)
