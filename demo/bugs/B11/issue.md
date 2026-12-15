# Returns refused for orders that were delivered late
Our policy says items can be returned up to 30 days after delivery. A customer whose order was placed on 1 March but only delivered on 20 March tried to return it on 15 April, and the shop refused.

Steps:
1. Order created 2026-03-01, delivered 2026-03-20.
2. Ask for a return on 2026-04-15 (26 days after delivery).

Expected: return allowed.
Actual: "return window has closed".

This customer is upset because they still had the item in its original box.
