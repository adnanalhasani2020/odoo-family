# Native merchant discovery

For a verified family owner, discover companies that have either a confirmed
native sale.order or a posted customer account.move invoice for the owner's
exact res.partner, or an existing matjari.family.merchant.scope approval.
No phone/name fuzzy matching, parent-company matching, separate customer model,
new receivable account, or invoice copies. Drafts and cancelled orders are not
evidence. Historical transactions indicate a commercial relationship, not
creditworthiness or a right to buy on account.

The authenticated owner can request approval only for an evidenced company.
The request reuses the existing unique sponsor/company scope, initially
approved=False. Existing unapproved scopes are not re-created or re-approved;
a merchant administrator reviews them in the existing Merchant approvals menu.
Only approved scopes are exposed by the existing grant selector. Merchant
approval and the family grant are separate conditions.

The API exposes merchant company ID/name/currency, relationship evidence flag,
approval state and scope ID, not financial amounts, invoices or other customers.
This supports company-as-merchant in a single Odoo database only; it does not
discover separate tenant databases, POS-only transactions without the optional family POS addon, legacy accounts
unlinked to the verified contact, or merchants with no native transaction and
no manually approved scope. A future marketplace adapter can override
_family_merchant_evidence using its existing authoritative relationship model.
Parallel requests from different families of one owner are protected by the
existing unique scope constraint; a concurrent loser may have to retry.
Requires installation, company access and concurrent request tests.
