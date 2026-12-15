# Customers can redeem more points than they have
A customer with 40 points redeemed 500 points at checkout and got 25.00 off. Their balance is now -460.

Steps:
1. Account with 40 points.
2. Redeem 500 points.

Expected: an error saying only 40 points are available, and the balance stays at 40.
Actual: the redemption goes through and the balance goes negative.
