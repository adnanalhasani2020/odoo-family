# Checkout adapter contract

This addon does not create a new accounting or inventory engine. A future adapter
for sale.order, POS or marketplace must use native merchant orders and accounting.
Do not expose _reserve or _settle through generic RPC or a public route.

1. Authenticate the actual buyer; obtain buyer from the trusted session.
2. Resolve the merchant and the native sponsor/customer account with merchant
   authorization. A scope is approval to delegate, not a receivable account.
3. Construct the native order using the sponsor's existing partner and actual
   merchant prices, taxes and products; record actual buyer separately in the
   checkout adapter, not as a second accounting customer.
4. Compute final amount server-side in the merchant company currency.
5. Use a unique stable native document identifier as reference. Call
   grant._reserve(buyer, company, products, total, reference) in the same
   transaction as the native order confirmation. A failed reservation must
   prevent confirmation. Never reserve client-supplied amounts.
6. Call grant._settle(reference, True) on final acceptance or False on a genuine
   cancellation of an unposted reservation. Both are idempotent for their own
   resulting state. Revoking a grant prevents new purchases; it does not erase
   already reserved or posted obligations.
7. Do not use this contract for split payment, foreign currency, refunds or
   offline approval until the adapter implements and tests those semantics.
8. Confirmations, edits, cancellations, API calls and POS sync must all enforce
   the same policy. Draft orders alone are not approval. Do not release a
   reservation on timeout unless the native order is definitively cancelled.

Family-level row updates establish a serialization point for grant configuration and spending across
members; merchant scope row locking coordinates approval changes. Native
transaction rollback rolls back reservation updates. Real concurrency tests,
order amendment tests and channel-specific security tests remain required.
