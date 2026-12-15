# Light parcels are charged the highest shipping rate
A customer ordered a single tea packet (0.3 kg, order total 12.00) and was charged 14.99 for shipping.

Steps:
1. Put one Tea (0.3 kg) in the cart, total under 50.00.
2. Go to checkout and look at the shipping line.

Expected: 4.99, the rate for parcels up to 1 kg on our shipping page.
Actual: 14.99, which is the rate for parcels between 5 and 20 kg.

Heavy parcels look right. It is the small ones that are overcharged, and they are most of our orders.
