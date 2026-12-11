# Family POS preparation

Install matjari_family_pos only when native point_of_sale and matjari_family_sale
are installed. No new POS order, customer, payment method, stock or invoice
model is created. The merchant discovery hook now includes positive paid/done
native POS orders for the verified owner's exact contact.

The authenticated member can query /family/v1/pos/eligibility with their own
grant ID, a native POS config ID and a list of product IDs. The server reuses
the existing family purchase-policy check, company/currency and native product
availability/category checks. It returns the lowest applicable remaining cap,
without exposing other members' spend breakdown. It does not accept client
prices or totals. It does not reserve, approve or create an order. The explicit
authorization/reservation/checkout_supported flags are false. This is a
snapshot, not a promise of funds or final availability; session status can change.

Native POS synchronization accepts offline drafts and saved payments, and its
ordinary customer-account payment method has independent accounting semantics.
This addon does not yet intercept or authorize those payments. Do not enable
delegated POS purchases based on this preview. A later online-only checkout
adapter must bind authenticated member consent to the actual native order,
recompute totals server-side, reserve and settle atomically with native POS
validation, prevent changes/retries, and integrate refunds and cash/payment
methods. Ordinary native POS sales are not modified by this stage.

Installation, access, native POS fixture, concurrent checkouts and actual
offline/sync tests are still required.
