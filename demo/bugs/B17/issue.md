# Split payments are one cent short
When a customer splits a 10.00 payment over 3 cards, the parts are 3.33, 3.33 and 3.33. That is 9.99, so the payment gateway rejects the order as underpaid.

Expected: the parts add up to exactly the order total (for example 3.34, 3.33, 3.33).
Actual: one cent goes missing and the payment is rejected.

Even splits like 10.00 over 2 work.
