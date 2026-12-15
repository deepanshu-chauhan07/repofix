import pytest

from shop.inventory import Inventory


def test_negative_shipment_rejected():
    inv = Inventory({"MUG-01": 4})
    with pytest.raises(ValueError):
        inv.ship("MUG-01", -5)
    assert inv.stock["MUG-01"] == 4
