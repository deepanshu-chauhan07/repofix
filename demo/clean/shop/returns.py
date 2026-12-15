"""Return policy: items can be returned up to 30 days after delivery."""

from datetime import date

from shop.orders import Order

RETURN_WINDOW_DAYS = 30


def can_return(order: Order, today: date, window_days: int = RETURN_WINDOW_DAYS) -> bool:
    if order.delivered_on is None:
        return False
    return (today - order.delivered_on).days <= window_days
