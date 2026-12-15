# Coupon code "save10" not recognised
Customers type coupon codes by hand on their phones. When they type "save10" or "SAVE10 " (with a trailing space from autocomplete), checkout says the coupon does not exist.

Steps:
1. Enter the code ` save10 ` at checkout.

Expected: the SAVE10 coupon is found. Codes should not depend on upper or lower case or surrounding spaces.
Actual: "unknown coupon". Only typing exactly `SAVE10` works.
