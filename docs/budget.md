# Shared family cap

The owner may set an optional cumulative cap for a family and an already
approved merchant scope. All active reservations and committed purchases
for every member in that family and merchant count, including revoked
permissions and removed members. Existing individual caps still apply.
Cancellation releases an existing commitment; no duplicate payment,
invoice, journal entry or product model is introduced.

Both individual and shared cap checks run in the reservation transaction
under the existing family serialization lock. Quote checks are informational;
merchant confirmation rechecks. A new budget cannot be lower than existing
commitments. Limit changes are tracked with Odoo mail.thread. A null limit
disables the cap; existing history remains. The budget is company-currency
only and not a platform-wide, multi-currency or periodic budget.

Runtime transaction/concurrency and access tests are required before use.
