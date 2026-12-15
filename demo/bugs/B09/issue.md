# Customers get loyalty points they did not earn
Finance noticed that loyalty points do not match our rules: 1 point for every full 10.00 spent.

Example: an order of 19.00 gave the customer 2 points. It should give 1, because only one full 10.00 was spent. An order of 9.50 gave 1 point instead of 0.

Expected: points are only given for each complete 10.00 of the order total.
Actual: orders just below the next 10 get an extra point.

Over a month this adds up to a lot of free money.
