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

## Optional periodic caps

Both individual grants and enabled shared budgets support simultaneous daily,
weekly and monthly limits. Every applicable cap must pass; the existing cumulative
cap still applies. Zero stored value means disabled. API accepts positive values
or null, not zero; omitted keys remain unchanged. The owner can configure caps,
not the member. Disabling a shared budget disables all of its checks until re-enabled.

Calendar boundaries are UTC midnight, Monday-to-Monday, first-of-month to
first-of-next-month. The reservation creation timestamp determines the period,
including for commitments settled later; existing unsettled reservations still
count in the cumulative cap. Released commitments no longer count. All calculations
read the same existing spend rows, without scheduled resets, balance copies or new
ledger tables. Real transaction boundary and concurrent purchase tests remain required.
