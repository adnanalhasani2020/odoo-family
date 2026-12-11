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

## Experimental native service checkout

The separate eligibility endpoint remains informational. An authorized POS
manager uses action_family_pos_prepare(grant_id) on an existing native unpaid
draft with the sponsor as customer. The method returns a one-time opaque
challenge and expires in 10 minutes or at grant expiry. Send the order ID
and challenge privately to the intended member. Only that verified member
can preview and accept via /family/v1/pos/checkout/preview and /accept.
Accept requires the digest from preview, and does not reserve funds.
Manager calls action_family_pos_finalize on the same draft. The server
revalidates the session, member, merchant, products, native recomputed
total and digest; reserves via existing family spend; creates a native
customer-account (pay_later) payment; calls native _process_saved_order;
requires a posted invoice matching the approved amount; settles the spend.
The transaction must roll back if any stage fails. Retry of a committed order
does not create another payment. Manager can cancel pending drafts with
action_family_pos_abort. There is no POS UI integration yet; use authenticated
RPC only in a disposable test database.

Restricted to positive regular service lines, a single native pay_later
method, no cash rounding/tips/mixed payment/goods. Merchant manager authors
prices/taxes using native draft; member cannot send them. No goods, POS refund
cap release, offline approvals, or native invoice correction workflow yet.
The order/line/payment guards require compatibility and contention tests,
especially POS sync, session closure, invoice generation and other addons.
Native ordinary POS sales are not converted into family orders.
The earlier preview-only description refers to the eligibility endpoint;
this experimental checkout path is not production validated.

## Member refusal and order history

The authenticated intended buyer can POST /family/v1/pos/checkout/decline with
order_id and the original challenge code, before expiry and while pending or
accepted. Decline clears the challenge and prevents finalization; no cap is
reserved. The manager must cancel the native unpaid draft using the existing
abort action. A previous per-purchase owner approval does not override refusal.

POST /family/v1/pos/checkout/history (before_id optional) returns up to 50
native linked order summaries to the verified buyer or sponsor only, including
expired display state. No challenge, secret hash or invoice details are returned.

Standard refunds explicitly referencing a linked POS order/line are blocked
until the dedicated native refund and cap-credit workflow exists. Ordinary POS
orders remain eligible for ordinary refunds. This restriction does not implement
accounting reversals or prohibit unrelated manual accounting documents.

## Accounting protection and challenge renewal

A committed family POS invoice is protected from cancellation, reset to draft,
linked reversals and financial line edits. The usual receivable settlement
and reconciliation fields are not deliberately frozen. This guard does not
implement POS refunds, nor does it guarantee that unrelated manual accounting
entries are prevented. Test session closure, reconciliation and normal invoices
on a real server before production use.

A POS manager may call action_family_pos_refresh_challenge on an unchanged
pending unpaid order. The old challenge is invalidated and a new ten-minute
challenge (bounded by the grant expiration) is returned. Accepted, declined,
cancelled and committed orders cannot be renewed. No funds are reserved.

## Experimental full native service refund

The manager action action_family_pos_full_refund requires both POS manager
and accounting manager rights (or superuser). It accepts no client financial
values. Only a committed, fully invoiced positive service order with a single
native pay_later payment and an open session on the same POS is supported.
No previous refund, reversal, or credit may exist. Native refund creation,
negative customer-account payment, native posted out_refund and restoration
of the original commitment occur in one transaction. Both orders are linked
and protected; repeating the action returns the existing result. This is not
cash repayment and does not promise settlement/reconciliation; native accounts
remain the source of truth. Partial refunds, goods, offline flows, taxes changed
after original sale and session closing must be tested separately. The original
one-time purchase authorization is not automatically rearmed.

## Experimental partial service refund

The same dual-authority merchant action accepts a unique request key (16–100
ASCII letters/digits/hyphen/underscore) and a list of original POS line IDs and
positive quantities (up to six decimals). It never accepts a price or total.
Existing posted native refunds must match cumulative family credit; quantities
and money cannot exceed the original outstanding commitment. A retry with
the same key and identical line selection returns its original result; a key
with changed quantities is rejected. Remaining quantities can be refunded by
another partial request; the full-refund action is not used after partial
refunds. Original and refund orders remain linked and protected. Partial
refunds are not cash payments and do not rearm single-purchase grants.
Rounding discrepancies and changed taxes may require manual review. Runtime
tests for partial, duplicate, changed-key and over-quantity behavior are
required before merge; goods and offline checkout remain unsupported.

## Native session lifecycle regression

Tests cover closing an invoiced family purchase session, refunding it in a new
session, closing the refund session, blocking closure while a family draft is
pending, and competing accepted drafts that together exceed the cap. The latter
is a sequential contention regression (not a separate-transaction concurrency
proof). No additional financial or session ledger is introduced.

## Experimental native POS goods adapter

Install the separate optional matjari_family_pos_stock addon with native
pos_stock. Only untracked inventory products with immediate direct internal
to customer delivery are supported. Available quantities are checked at
prepare, consent and finalize. The actual native completed picking and its
quantities must match before the family commitment settles; pending stock
operations cause rollback. No goods refunds, tracked items, ship-later,
consignment or session-end stock processing are supported by this candidate.
The availability check is not a guarantee against concurrent ordinary POS
stock sales; native inventory contention and stock evidence mutation require
additional review before production. Full test profile includes the addon.

## Experimental untracked goods refunds and evidence protection

The optional POS stock adapter reuses the native financial refund workflow.
Before any credit, completed original picking and prior return pickings must
match original products, units, quantities and exact direct locations.
The new native return must be done before the cap is restored. Partial and
full goods refunds use the same native credit and idempotency logic. Completed
linked pickings, moves and move lines are protected; native linked stock-only
returns cannot bypass the dedicated workflow. This is intentionally restricted
to untracked, unpackaged, non-consignment goods in the original locations.
Independent manual inventory adjustments are not prevented. Runtime validation,
ordinary stock operation regression, stock contention and tracked goods are
still required before production use.

## Experimental tracked goods in POS

One existing unambiguous lot per line, or one unique serial with quantity one
per line. The consent digest binds selected lot IDs/names and source location.
Native stock details must match each selected product and lot/serial quantity;
refunds reuse the original line and its lot identity. Serial partial refunds
select an entire quantity-one line. No new lots, mixed lots per line, packages,
consignment, offline, ship-later, or session-end delivery. Direct changes to POS
lot records are blocked on protected orders. This candidate needs runtime tests
and broader stock contention review before production use.

For every goods order the consent digest also binds the native source,
customer destination and operation type. Pending goods challenges from the
previous experimental version require cancellation and fresh consent.
After delivery, exact source stock availability must not be negative.
Tests reject unknown/duplicate serials and stock lost after consent.
This is a fail-closed check within the transaction, not a proof of safety
against every concurrent ordinary POS transaction.
