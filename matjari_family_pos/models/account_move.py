"""Protect the native invoices backing committed online family POS purchases."""
from odoo import api, models, _
from odoo.exceptions import UserError

from .checkout import _REFUND_TOKEN

MOVE_FIELDS = {"state", "move_type", "company_id", "currency_id", "partner_id",
               "invoice_line_ids", "line_ids", "amount_total", "amount_untaxed",
               "amount_tax", "journal_id", "date", "invoice_date", "reversed_entry_id",
               "fiscal_position_id", "invoice_cash_rounding_id", "invoice_currency_rate",
               "tax_totals", "pos_order_ids"}
LINE_FIELDS = {"move_id", "product_id", "product_uom_id", "quantity", "price_unit",
               "discount", "tax_ids", "tax_line_id", "tax_repartition_line_id",
               "amount_currency", "balance", "debit", "credit", "account_id",
               "currency_id", "partner_id", "display_type", "price_total",
               "price_subtotal"}


class AccountMove(models.Model):
    _inherit = "account.move"

    def _family_pos_invoice_guard(self):
        orders = self.sudo().pos_order_ids
        orders._family_pos_lock()
        if orders.filtered(lambda o: o.family_pos_status == "committed"):
            raise UserError(_("A committed family POS invoice requires the dedicated correction workflow."))

    def write(self, vals):
        if MOVE_FIELDS.intersection(vals):
            self.check_access("write")
            self._family_pos_invoice_guard()
        return super().write(vals)

    def button_draft(self):
        self.check_access("write")
        self._family_pos_invoice_guard()
        return super().button_draft()

    def button_cancel(self):
        self.check_access("write")
        self._family_pos_invoice_guard()
        return super().button_cancel()

    def _reverse_moves(self, default_values_list=None, cancel=False):
        self._family_pos_invoice_guard()
        return super()._reverse_moves(default_values_list, cancel)

    def _post(self, soft=True):
        original = self.sudo().reversed_entry_id
        if not (self.env.context.get("_family_pos_refund_token") is _REFUND_TOKEN
                and original.pos_order_ids.ids == [self.env.context.get("_family_pos_refund_original")]):
            original._family_pos_invoice_guard()
        return super()._post(soft=soft)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos_invoice(self):
        self._family_pos_invoice_guard()


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(["move_id"]).get("move_id")
        moves = self.env["account.move"].browse([
            vals.get("move_id", default) for vals in vals_list if vals.get("move_id", default)])
        moves._family_pos_invoice_guard()
        lines = super().create(vals_list)
        lines.move_id._family_pos_invoice_guard()
        return lines

    def write(self, vals):
        if LINE_FIELDS.intersection(vals):
            self.check_access("write")
            moves = self.move_id | self.env["account.move"].browse(vals.get("move_id") or [])
            moves._family_pos_invoice_guard()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos_invoice_line(self):
        self.move_id._family_pos_invoice_guard()
