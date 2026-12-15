from decimal import Decimal

import pytest

from shop.loyalty import Account


def test_cannot_redeem_more_than_balance():
    acct = Account(40)
    with pytest.raises(ValueError):
        acct.redeem(500)
    assert acct.points == 40


def test_can_redeem_whole_balance():
    acct = Account(100)
    assert acct.redeem(100) == Decimal("5.00")
    assert acct.points == 0
