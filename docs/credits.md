# Native credit note restoration

An accounting administrator uses the standard Odoo credit note workflow, posts
the document, and then explicitly clicks Restore family cap. No duplicate invoice,
credit note, journal entry, stock move or payment is generated. The original
family spend retains its amount; the cumulative credited amount is tracked using
the native account.move links. Both individual and shared cap calculations use
net commitments. The reduction applies to the original purchase's calendar
period, not as new spending capacity in an unrelated past period.

Initial scope: one fully invoiced delegated sale, one original posted invoice,
one currency/company/customer; credit notes must be native reversals linked to
that invoice with intact sale line links, matching product, unit, price, tax and
discount. Positive quantities cannot cumulatively exceed original quantities;
credit totals cannot exceed the original amount. Full and partial credits within
these restrictions are supported in code. Repeating the apply action is idempotent.
Unsupported invoices or credits are not eligible to restore the cap.

Applying a credit preserves the financial source: subsequent edits/reset/delete
of the credited note or original invoice are blocked for key financial fields;
re-invoicing the same linked sale and reversing applied credits are not supported.
Normal reconciliation is not intended to be blocked but requires runtime tests.
This recognizes posted accounting credit, not proof of cash refund. Goods require the optional native stock evidence adapter (see docs/stock.md); without it they fail closed. Payments, multi-invoice allocation, rounding/tax edge cases, foreign currency, corrective reversals and POS remain unimplemented.
Do not use commercially until transaction/concurrency, access, accounting and
stock workflow tests succeed on the actual Odoo version and installed addons.
