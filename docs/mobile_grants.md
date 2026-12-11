# Mobile purchase permission display

Existing /family/v1/commerce/grants responses retain their existing fields and
add scope_id, company_id, remaining, status and checkout_authorized (always false).
Remaining is the individual cumulative balance, not the available shared or
periodic budget. Status is one of revoked, merchant_unapproved,
account_unavailable, currency_changed, expired, not_started,
single_purchase_unavailable, limit_exhausted, active. "active" does not promise
a purchase will be permitted: schedule, product rules, all caps, native price,
merchant and transaction approval remain checked by the actual checkout.
The member sees only their active membership's grants; the owner sees history.

POST /family/v1/commerce/grant/activity (grant_id, before_id optional)
returns up to 50 existing permission audit rows, newest first, with id, event,
actor, created_at, details (JSON object) and next_before_id. Only the verified
family owner can use this route, including on revoked historical grants.
It reuses existing audit rows rather than creating another log.
