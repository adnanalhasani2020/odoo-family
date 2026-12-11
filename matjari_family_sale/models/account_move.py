from collections import defaultdict

from odoo import api, fields, models, _, SUPERUSER_ID
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_compare


CREDIT_FIELD = "family_credit_spend_id"
MOVE_FIELDS = {"state", "move_type", "reversed_entry_id", "partner_id", "company_id",
               "currency_id", "invoice_line_ids", "line_ids", "amount_total", "amount_tax",
               "amount_untaxed", "fiscal_position_id", "invoice_cash_rounding_id",
               "invoice_date", "date", "journal_id", "invoice_currency_rate", "tax_totals"}
LINE_FIELDS = {"move_id", "sale_line_ids", "product_id", "product_uom_id", "quantity",
               "price_unit", "discount", "tax_ids", "tax_line_id", "tax_repartition_line_id",
               "amount_currency", "balance", "debit", "credit", "account_id", "currency_id",
               "partner_id", "display_type", "price_subtotal", "price_total"}


class AccountMove(models.Model):
    _inherit = "account.move"

    family_credit_spend_id = fields.Many2one("matjari.family.spend", readonly=True,
        copy=False, ondelete="restrict", index=True, groups="account.group_account_manager")
    family_credit_candidate = fields.Boolean(compute="_compute_family_credit_candidate")

    @api.depends("state", "move_type", "reversed_entry_id")
    def _compute_family_credit_candidate(self):
        for move in self:
            move.family_credit_candidate = bool(move.move_type == "out_refund"
                and move.state == "posted" and move.reversed_entry_id
                and move.sudo().reversed_entry_id.invoice_line_ids.sale_line_ids.order_id.filtered("family_grant_id"))

    def _family_orders(self):
        docs = self.sudo() | self.sudo().reversed_entry_id
        return docs.invoice_line_ids.sale_line_ids.order_id.filtered("family_grant_id")

    def _family_credit_frozen(self):
        docs = self.sudo()
        return docs.filtered(CREDIT_FIELD) | self.env["account.move"].sudo().search([
            ("reversed_entry_id", "in", docs.ids), (CREDIT_FIELD, "!=", False)]).reversed_entry_id

    def _family_guard_edit(self):
        self._family_orders()._family_lock()
        if self._family_credit_frozen():
            raise UserError(_("A document used to restore a family cap is retained unchanged."))

    def _family_validate_credit_line(self, sale_line, quantity):
        """Goods require an installed stock evidence adapter, never an invoice alone."""
        if sale_line.product_id.type != "service":
            raise ValidationError(_("Install the family stock adapter and validate the physical return first."))

    def action_family_apply_credit(self):
        self.ensure_one()
        self.check_access("write")
        if self.env.uid != SUPERUSER_ID and (not self.env.user.has_group("account.group_account_manager")
                or self.company_id not in self.env.user.company_ids):
            raise AccessError(_("Only an authorized accounting administrator may restore a family cap."))
        note = self.sudo()
        original = note.reversed_entry_id
        orders = original.invoice_line_ids.sale_line_ids.order_id
        if len(orders) != 1 or not orders.family_grant_id:
            raise ValidationError(_("One original family sale is required."))
        order = orders
        order._family_lock()
        order.family_grant_id.member_id.family_id._lock()
        note.invalidate_recordset()
        original.invalidate_recordset()
        if note.family_credit_spend_id:
            return True
        if (note.reversed_entry_id != original or note.move_type != "out_refund"
                or note.state != "posted" or original.move_type != "out_invoice"
                or original.state != "posted" or order.state != "sale"
                or note.company_id != order.company_id or original.company_id != order.company_id
                or note.currency_id != order.currency_id or original.currency_id != order.currency_id
                or note.partner_id != original.partner_id
                or original.partner_id != order.partner_invoice_id):
            raise ValidationError(_("Credit note identity, state or currency mismatch."))
        rounding = order.currency_id.rounding
        invoices = order.invoice_ids.filtered(lambda m: m.move_type == "out_invoice" and m.state != "cancel")
        if invoices != original or float_compare(original.amount_total, order.amount_total,
                                                  precision_rounding=rounding):
            raise ValidationError(_("A single fully invoiced family sale is required."))
        spend = self.env["matjari.family.spend"].sudo().search([
            ("grant_id", "=", order.family_grant_id.id), ("reference", "=", order._family_reference()),
            ("state", "=", "posted")], limit=1)
        if not spend or float_compare(spend.amount, original.amount_total, precision_rounding=rounding):
            raise ValidationError(_("Original family commitment does not match the invoice."))
        source = {}
        for line in original.invoice_line_ids.filtered(lambda l: l.display_type == "product"):
            sale = line.sale_line_ids
            if (len(sale) != 1 or sale.order_id != order or sale.id in source
                    or line.product_id != sale.product_id or line.product_uom_id != sale.product_uom_id
                    or float_compare(line.quantity, sale.product_uom_qty, precision_digits=6)
                    or line.price_total < 0 or line.quantity <= 0):
                raise ValidationError(_("Unsupported original invoice allocation."))
            source[sale.id] = line
        if set(source) != set(order.order_line.filtered(lambda l: not l.display_type).ids):
            raise ValidationError(_("Invoice must cover all original sale lines."))
        applied = self.env["account.move"].sudo().search([(CREDIT_FIELD, "=", spend.id)])
        if any(m.reversed_entry_id != original or m.state != "posted" for m in applied):
            raise ValidationError(_("Existing credit links require review."))
        credited = defaultdict(float)
        notes = applied | note
        for move in notes:
            if move.reversal_move_ids.filtered(lambda m: m.state != "cancel"):
                raise ValidationError(_("A reversed credit note cannot restore a family cap."))
            lines = move.invoice_line_ids.filtered(lambda l: l.display_type == "product")
            if not lines or move.amount_total <= 0:
                raise ValidationError(_("Positive native credit required."))
            for line in lines:
                sale = line.sale_line_ids
                src = source.get(sale.id) if len(sale) == 1 else None
                if (not src or line.product_id != src.product_id or line.product_uom_id != src.product_uom_id
                        or line.quantity <= 0 or line.price_unit != src.price_unit
                        or line.discount != src.discount or line.tax_ids != src.tax_ids
                        or line.price_total < 0):
                    raise ValidationError(_("Credit lines must match the original sale products and pricing."))
                credited[sale.id] += line.quantity
                if float_compare(credited[sale.id], src.quantity, precision_digits=6) > 0:
                    raise ValidationError(_("Credited quantity exceeds the original invoice."))
        for sale_id, qty in credited.items():
            note._family_validate_credit_line(source[sale_id].sale_line_ids, qty)
        total = order.currency_id.round(sum(notes.mapped("amount_total")))
        if float_compare(total, spend.amount, precision_rounding=rounding) > 0:
            raise ValidationError(_("Credit exceeds the original family commitment."))
        if float_compare(sum(applied.mapped("amount_total")), spend.refunded_amount, precision_rounding=rounding):
            raise ValidationError(_("Existing credit totals require review."))
        order.family_grant_id._record_native_credit(order._family_reference(), total, "account.move:%s" % note.id)
        super(AccountMove, note).write({CREDIT_FIELD: spend.id})
        return True

    @api.model_create_multi
    def create(self, vals_list):
        if any(CREDIT_FIELD in vals for vals in vals_list) or "default_" + CREDIT_FIELD in self.env.context:
            raise AccessError(_("Family credit links are assigned only by the credit workflow."))
        return super().create(vals_list)

    def write(self, vals):
        if CREDIT_FIELD in vals:
            raise AccessError(_("Family credit links cannot be edited."))
        if MOVE_FIELDS.intersection(vals):
            self.check_access("write")
            self._family_guard_edit()
            if vals.get("state") == "posted" and self.sudo().reversed_entry_id.filtered(CREDIT_FIELD):
                raise UserError(_("Reversing an applied family credit requires a dedicated correction workflow."))
        return super().write(vals)

    def _post(self, soft=True):
        orders = self._family_orders()
        orders._family_lock()
        if self.sudo().reversed_entry_id.filtered(CREDIT_FIELD):
            raise UserError(_("Reversing an applied family credit requires a dedicated correction workflow."))
        for move in self.sudo().filtered(lambda m: m.move_type == "out_invoice"):
            for order in move._family_orders():
                if self.env["account.move"].sudo().search_count([
                    (CREDIT_FIELD, "!=", False), ("reversed_entry_id", "in", order.invoice_ids.ids)]):
                    raise UserError(_("Re-invoicing a credited family sale is not supported."))
        return super()._post(soft=soft)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_credit(self):
        self._family_guard_edit()


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    @api.model_create_multi
    def create(self, vals_list):
        moves = self.env["account.move"].browse([v.get("move_id") for v in vals_list if v.get("move_id")])
        moves._family_guard_edit()
        return super().create(vals_list)

    def write(self, vals):
        if LINE_FIELDS.intersection(vals):
            self.check_access("write")
            moves = self.move_id
            if vals.get("move_id"):
                moves |= self.env["account.move"].browse(vals["move_id"])
            moves._family_guard_edit()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_credit(self):
        self.move_id._family_guard_edit()
