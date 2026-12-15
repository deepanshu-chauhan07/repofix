# Same customer registered twice because of a space in the email
We have duplicate customer records. One example: "asha@example.com" and " Asha@Example.com" (with a leading space, pasted from an email signature) were saved as two different customers.

Steps:
1. Register with ` Asha@Example.com`.
2. Register again with `asha@example.com`.

Expected: both resolve to the same stored email, so the second registration finds the existing account.
Actual: two separate accounts are created.
