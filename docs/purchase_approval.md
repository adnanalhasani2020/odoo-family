# Document-bound purchase approval
Owner enables require_purchase_approval using /family/v1/commerce/grant/approval_required.
Buyer requests approval of their own saved native sale quote via /family/v1/sale/purchase_approval.
For POS, authenticated member acceptance creates the request if enabled.
Owner/member list via /family/v1/commerce/purchase_approvals; owner decides at /decide,
buyer withdraws at /withdraw. Source is a trusted server document, not client price.
Approvals expire after 24 hours or earlier grant/POS expiry. Approval alone does not
reserve, pay or change the limit. Reservation consumes approval in the same transaction,
checks exact amount, product set and digest, and enforces every spending rule.
Policy and merchant approval changes invalidate unused approvals.
This is one purchase consent within a valid grant, not an independent one-time grant.
Requires actual runtime, contention and security tests.
