# Discount applied twice when cart has a bundle item
Hi, a customer complained that their total looked too low and I think they're right.

Steps:
1. Add the Mug (MUG-01, currently on promotion) to the cart as part of the "breakfast" bundle.
2. Add a Plate (PLT-03) to the same bundle.
3. Look at the cart total.

Expected: 16.20 (18.00 minus the 10% bundle discount).
Actual: 14.20.

It looks like the mug gets its own promotion AND the bundle discount. Bundles are supposed to replace product promotions, not stack with them. We're losing money on every bundle that contains a promoted item.
