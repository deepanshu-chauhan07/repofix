from decimal import Decimal

import pytest

from shop.loyalty import Account, points_for


def test_points_for_round_amounts():
    assert points_for(Decimal("100.00")) == 10
    assert points_for(Decimal("25.00")) == 2


def test_negative_total_rejected():
    with pytest.raises(ValueError):
        points_for(Decimal("-1"))


def test_earn_and_redeem():
    acct = Account(250)
    assert acct.redeem(100) == Decimal("5.00")
    assert acct.points == 150
    acct.earn(Decimal("30.00"))
    assert acct.points == 153


def test_redeem_must_be_positive():
    with pytest.raises(ValueError):
        Account(50).redeem(0)
