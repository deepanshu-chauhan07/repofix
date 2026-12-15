# Shipping a negative quantity increases stock
Someone in the warehouse entered -5 as the shipped quantity by mistake, and the stock for that SKU went UP by 5. The low-stock report then hid an item that was actually running out.

Steps:
1. Stock MUG-01 = 4.
2. Ship -5 of MUG-01.

Expected: an error, a shipment needs a positive quantity, and the stock stays at 4.
Actual: no error and the stock is now 9.
