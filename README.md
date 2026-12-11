# Odoo Family | إدارة الأسرة

Independent Odoo addons. This repository contains no Odoo core, phone verification,
customer/accounting engine or product catalog. Target: Odoo 20.0 (development, installation-tested in isolated CI;
not production-certified). Install matjari_phone_identity from the corresponding
branch of its independent repository before installing matjari_family.

## Modules
- matjari_family: verified-user family, invitation/acceptance, removal, audit, authenticated API.
- matjari_family_commerce: merchant-approved scope, product allow/deny lists, validity,
  cumulative spending cap, reservation/settlement interface. Optional native Sale adapter; no POS interception.

- matjari_family_sale: native buyer quotation and merchant confirmation; see docs/sale.md.
- matjari_family_stock: optional native delivery/return evidence adapter; see docs/stock.md.
- matjari_family_pos: optional POS relationship discovery, online checkout and native service refunds; see docs/pos.md.
- matjari_family_pos_stock: optional native POS goods delivery and return adapter, including restricted existing lot/serial tracking.

Install by adding this repository and the phone identity repository to addons_path,
updating the Apps list, and installing the desired module. Use a fresh test database.
Do not enable delegated real purchases until a merchant checkout adapter is implemented
and tested. Company = merchant in this initial adapter contract, not a universal store ID.
All amounts are in merchant company currency. No exchange conversion in this module.

## Identity
The phone addon is the sole identity authority. Family uses its existing
matjari.phone.identity model and canonical_phone function. Membership references
res.users, so a verified number change does not break membership. No OTP or login
implementation here. Member consent is required. Client contact labels are presentation
only and are not an identity proof.

## API
Authenticated Odoo JSON-RPC routes, session user derived server-side:
- /family/v1/list (no args)
- /family/v1/create (name)
- /family/v1/invite (family_id, phone)
- /family/v1/respond (membership_id, accept: boolean)
- /family/v1/remove (membership_id)
- /family/v1/commerce/scopes (family_id)
- /family/v1/commerce/catalog (family_id, scope_id, query, offset)
- /family/v1/commerce/grants (family_id)
- /family/v1/commerce/history (grant_id, before_id optional)
- /family/v1/commerce/grant (membership_id, scope_id, starts_at, ends_at, limit, mode, product_ids)
- /family/v1/commerce/revoke (grant_id)
- /family/v1/sale/quote (grant_id, request_key, lines)
- /family/v1/sale/orders (before_id optional)

Dates UTC, Odoo datetime format. Grant mode all/allow/deny. Amount limit > 0.
No portal ACL for underlying models: routes use narrowly scoped private services.
Commerce scopes are manually approved by Settings administrators for their allowed
companies. The sale adapter now discovers candidate merchant relationships from native confirmed orders and posted invoices for the verified owner's exact contact; approval remains separate.
Product IDs must be active/saleable and either shared or in the merchant company.

## Checkout contract (server-side only)
See docs/checkout.md. No direct client endpoint accepts a spend amount.
The checkout adapter must calculate totals/products from real merchant documents,
verify the authenticated buyer and merchant, reserve in the same transaction,
and bind the reservation to the actual native order. The optional Sale adapter implements an initial native quote/confirm flow; other channels require their own integration.

## Version policy
main is the initial 20.0 development line. Port in separate branches after actual
installation/security tests for each Odoo release. No SQLite. No edits to Odoo core.
LGPL-3.0-or-later for newly written addon code.

Production gates: installation and transaction concurrency tests, invitation rate limiting,
merchant account discovery integration tests, native checkout integration tests, mobile family UI,
localization, and a security review. The API does not implement these external components.

Static checks: `python3 checks/check_addons.py`. A GitHub Actions job runs these checks on main and version branches. These are not Odoo runtime tests.

Confirmed service order cancellation: the native cancellation action restores the family cap only for orders with no invoices, payments, deliveries or stock pickings. Other cancellations/refunds remain unsupported. See docs/sale.md.

Shared merchant budget: `/family/v1/commerce/budget` (family_id, scope_id) and `/family/v1/commerce/budget/set` (family_id, scope_id, limit). Only the family owner may read/change the shared budget. A positive amount enables it; null disables it. It sums existing reserved/posted commitments for all members of that family and merchant, including historical grants, in a single currency. It does not create a second accounting ledger. The cumulative cap does not reset; optional daily, weekly and monthly caps can also be enabled. See `docs/budget.md`.

Periodic API: /family/v1/commerce/grant/periods (grant_id, limits), /family/v1/commerce/budget/periods (family_id, scope_id, limits). The limits object accepts daily, weekly, monthly positive amounts or null to disable each; omitted keys stay unchanged. Periods are UTC calendar windows, week starts Monday. See docs/budget.md.

Limit increases: authenticated /family/v1/commerce/limit_requests (before_id optional), /submit (grant_id, kind, proposed, reason optional), /decide (request_id, accept), /withdraw (request_id), all under that prefix. kind is total/daily/weekly/monthly. See docs/limit_requests.md.

Credit notes: the sale adapter supports explicitly applying eligible native posted credit notes to family caps, with immutable source links and cumulative credit validation. See docs/credits.md. No separate refund/accounting document is created. Goods credits now require completed physical return evidence through the stock adapter.

Native merchant discovery: /family/v1/sale/merchant_accounts (family_id, after_company_id optional) and /family/v1/sale/merchant_accounts/request (family_id, company_id). Returns existing approvals and evidenced candidates, not credit balances. The existing merchant scope is reused, with approval initially false. See docs/merchant_accounts.md.

POS eligibility: `/family/v1/pos/eligibility` (grant_id, config_id, product_ids). This is a read-only preview, explicitly not a payment authorization, reservation, or offline permission. See docs/pos.md.

Experimental POS service checkout: manager prepares a saved native unpaid draft, member previews and explicitly accepts a short-lived challenge, manager finalizes with native customer account payment and invoice under the existing cap transaction. No offline use. Native refund and optional goods adapters are described in docs/pos.md. See docs/pos.md.

Runtime gate: `bash checks/run_odoo_tests.sh core` or `full` on a trusted host with the real Odoo and private phone checkouts. See docs/runtime_tests.md. Public CI does not expose private dependency source or logs.

Odoo 20 access definitions use native ir.access.csv (operation/domain); the old ir.model.access/ir.rule files are not loaded. No core or identity model is copied. Cross-repository runtime CI belongs in the private identity repository, with pinned independent public family and Odoo checkouts.

Family lifecycle: /family/v1/rename, /suspend, /archive. Suspension revokes existing grants; resume does not restore them. Archive retains history, removes memberships, revokes grants and prevents invitations. /family/v1/commerce/grant/purchase_limits accepts per_purchase and daily_count (null disables each; both values required). Daily count uses UTC and includes reserved and posted commitments, including fully credited posted purchases; released commitments do not count. See docs/lifecycle.md.

Purchase rules: `/family/v1/commerce/grant/purchase_rules` (grant_id, schedule, category_mode, category_ids). Schedule maps UTC weekdays 0=Monday through 6=Sunday to ordered [start,end] minute intervals; null disables, omitted weekdays are blocked. Category rule includes native descendants and is combined with the existing product rule (both must permit the purchase). No new category model. See docs/purchase_rules.md.

Optional owner approval for each purchase binds one native order, amount, products and digest. It never raises a cap. See docs/purchase_approval.md.

Family reports: `/family/v1/commerce/report` (family_id, start_date, end_date, optional membership_id/company_id/product_id/before_id). Separate currencies, owner-wide/member-own, gross/credits/net commitments, released and reserved totals, paginated source records. This is not an accounting or cash statement. See docs/reports.md.

Membership relationship labels are optional and informational; no financial permission follows from a label. /family/v1/relationship updates the owner's label. Native mail notifications cover invitation, response, removal, suspension/resume, archive, grant configuration/revocation, committed purchase, cancellation, credits and approvals. No new notification engine; actual delivery depends on Odoo mail configuration. Native scheduled alerts scan eligible grants for expiry within 72 hours, recent expiry, and at least 80% usage of the cumulative individual cap. See docs/alerts.md.

One-time purchase policy: `/family/v1/commerce/grant/single_purchase` accepts grant_id, enabled and optional rearm. Only owner can rearm explicitly. A reservation blocks concurrent attempts; a failed reservation can release the slot; a successful commitment consumes it permanently until explicit rearm even after cancellation or credit. Existing limits remain in force. No new merchant account.

Family activity: `/family/v1/activity` (family_id, before_id optional) returns paginated membership lifecycle audit events; owner sees all, members see their own only, including removed members' historical events.

Invitation route abuse controls: 10 attempts per UTC hour and 30 per UTC day across owned families. Expected failures return `id: null` and an `error` code; see `docs/invitation_guard.md`. Individual periodic and shared spending-cap alerts are also available; shared alerts go only to the owner.

Mobile grant lists include scope/company IDs, cumulative remaining amount and a server-calculated display status. Owner-only policy audit: `/family/v1/commerce/grant/activity` (grant_id, before_id optional). Status is not basket authorization; see `docs/mobile_grants.md`.

POS member refusal and scoped native order history are available via `/family/v1/pos/checkout/decline` and `/history`. Standard linked POS refunds are blocked; use the dedicated native correction workflow. Translation is deferred; use native Odoo translation mechanisms and stable API codes rather than hard-coded client-language labels.

Cap totals now use native ORM database aggregation for reserved/posted commitments, with mixed-currency rejection; checkout still uses existing locks. POS acceptance requires a 64-character consent digest.

Mobile category tree, barcode search and family-scoped Sale history: see docs/mobile_catalog.md.
Release readiness and outstanding work: see docs/release_readiness.md.
