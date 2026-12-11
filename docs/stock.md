# Family stock adapter

matjari_family_stock depends on matjari_family_sale and native sale_stock.
Auto-install occurs only when both dependencies are installed. There is no
separate inventory, return wizard, warehouse, stock quant or valuation ledger.

For goods, the base sale credit adapter now fails closed without a stock
evidence adapter. The stock adapter checks the original sale line's completed
internal-to-customer delivery and direct, completed customer-to-internal
return moves linked by origin_returned_move_id. Credit quantities summed across
applied native credit notes must not exceed proven returns. The original delivery
must be fully completed, and the product, unit, company and picking must match.
Services continue to use the existing accounting workflow.

This first conservative implementation excludes tracked products, dropship,
exchange, partial original deliveries and mixed units. Draft/assigned/cancelled
returns do not count. It does not create or validate any stock operation and
does not infer cash reimbursement. Native accounting administrator explicitly
applies the posted credit. Completed customer stock evidence used by a credited
sale is guarded against financial-evidence edits; further direct returns may
be completed, but additional delivery/exchange is unsupported.

Existing goods credits from an earlier build must be reviewed before upgrading:
the new check does not retroactively change already credited balances. Install
and exercise the entire flow in a disposable Odoo 20 database with the native
sale_stock module, especially stock validation, concurrency, multi-step routes,
backorders, access, corrections and upgrade behavior. Static checks alone do
not establish runtime compatibility.

A native stock regression test now exercises a delegated sale, completed delivery, assigned versus completed partial return, and over-credit rejection. It does not claim to test tracked lots/serials or the full posted credit-note accounting sequence; those remain separate runtime gates.
