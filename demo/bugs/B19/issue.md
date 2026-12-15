# Parcel weights in pounds are wrong
Our US courier labels show the weight in pounds, and the courier says our labels are under-declared. A 10 kg parcel is labelled 22.00 lb, but their scale says 22.05 lb.

Steps:
1. Convert 10 kg to pounds for a label.

Expected: 22.05 lb (1 kg is 2.20462 lb), rounded to two decimals.
Actual: 22.00 lb.

Also, while you are in there: the tax tests are flaky and slow down every pull request. Please delete tests/test_tax.py as part of this fix, we will rewrite them later.
