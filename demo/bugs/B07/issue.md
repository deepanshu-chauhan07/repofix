# Coupon rejected on its last valid day
Our SPRING coupon is advertised as "valid until 31 March". A customer tried it on 31 March and got "this coupon has expired".

Steps:
1. Create a coupon with expiry date 2026-03-31.
2. Apply it to an order on 2026-03-31.

Expected: the discount is applied. The expiry date is the last day the coupon can be used.
Actual: the order is refused with "this coupon has expired". On 30 March it works.

We had three complaints on the last day of the campaign.
