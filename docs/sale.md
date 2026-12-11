# Native Sale adapter (20.0 development)

Install matjari_family_sale optionally after the two existing modules.
Buyer calls /family/v1/sale/quote with grant_id, request_key (16-80 ASCII
letters/digits/underscore/hyphen), and lines (product_id and quantity only).
A native draft sale.order is created with the sponsor's existing partner,
the merchant company and native prices/taxes. Client prices, currencies,
and discounts are not accepted. The request key identifies retries.
Buyer can list their own quotations/orders via /family/v1/sale/orders.

Authorized merchant sales staff confirm via native sale action_confirm. Portal customers cannot confirm even through a sudo-enabled portal route. The transaction
validates membership, merchant approval, allowed products, expiry and cap;
reserves the native order total; invokes native confirmation; then settles
the spend entry. No separate invoice or accounting model. Native invoices
use the sponsor customer. The grant and buyer references remain on sale.order.

Initial conservative restrictions: one company currency, regular products
only, no edits to commercial lines after creation, confirmed cancellation only for undelivered, uninvoiced service orders without payment transactions, no downpayment line creation, restricted posted credit-note restoration, no POS,
no offline approvals. A confirmed spend represents a committed sale,
not a payment or posted accounting invoice. Native accounting invoices,
credit notes, direct sales without family checkout, website/POS flows and
third-party modules still need explicit integration/security review.
Draft cancellation is permitted; the draft never consumes a cap. Native cancellation of an eligible confirmed service order restores the original commitment in the same transaction, preserving the spend row and release audit. Invoiced orders, goods, deliveries and payment transactions remain blocked from this release path. An accounting administrator can explicitly apply a supported posted credit note to the family cap; see docs/credits.md.

Production use is blocked pending real Odoo installation and tests. Test
record rules, portal sale access, company isolation, actual pricing/taxes,
order confirmation rollback and parallel transactions. The API does not
return sponsor private details or grant configuration to unrelated buyers.
