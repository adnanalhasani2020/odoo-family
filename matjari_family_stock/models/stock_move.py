from odoo import api, models, _
from odoo.exceptions import UserError


MOVE_FIELDS = {"state", "quantity", "product_uom_qty", "uom_id", "product_id",
               "location_id", "location_dest_id", "sale_line_id", "origin_returned_move_id",
               "move_line_ids", "picking_id", "company_id"}
DETAIL_FIELDS = {"move_id", "quantity", "uom_id", "product_id", "lot_id", "lot_name",
                 "location_id", "location_dest_id", "company_id", "picking_id", "quant_id"}


class StockMove(models.Model):
    _inherit = "stock.move"

    def _family_stock_orders(self):
        moves = self.sudo()
        # Direct return and return-of-return are the supported evidence boundary.
        # Do not traverse arbitrary procurement chains.
        moves |= moves.origin_returned_move_id | moves.origin_returned_move_id.origin_returned_move_id
        return moves.sale_line_id.order_id.filtered("family_grant_id")

    def _family_credited_orders(self, orders):
        if not orders:
            return orders
        credits = self.env["account.move"].sudo().search([
            ("family_credit_spend_id", "!=", False),
            ("reversed_entry_id.invoice_line_ids.sale_line_ids.order_id", "in", orders.ids)])
        return credits.reversed_entry_id.invoice_line_ids.sale_line_ids.order_id & orders

    def _family_stock_guard(self):
        orders = self._family_stock_orders()
        orders._family_lock()
        done = self.sudo().filtered(lambda m: m.state == "done"
            and (m.location_id.usage == "customer" or m.location_dest_id.usage == "customer"))
        if self._family_credited_orders(done._family_stock_orders()):
            raise UserError(_("Completed stock evidence for an applied family credit cannot be edited."))

    def _action_done(self, cancel_backorder=False):
        orders = self._family_stock_orders()
        orders._family_lock()
        credited = self._family_credited_orders(orders)
        if credited:
            for move in self.sudo().filtered(lambda m: m.state not in ("done", "cancel")):
                if (move._family_stock_orders() & credited and
                        (move.location_dest_id.usage == "customer"
                         or move.origin_returned_move_id.origin_returned_move_id)):
                    raise UserError(_("Additional delivery or exchange after a family credit requires review."))
        return super()._action_done(cancel_backorder=cancel_backorder)

    def write(self, vals):
        if MOVE_FIELDS.intersection(vals):
            self.check_access("write")
            self._family_stock_guard()
            # Guard attaching a previously unrelated completed move to a family sale.
            if "sale_line_id" in vals or "origin_returned_move_id" in vals:
                targets = self.env["stock.move"].sudo().browse(vals.get("origin_returned_move_id") or [])
                lines = self.env["sale.order.line"].sudo().browse(vals.get("sale_line_id") or [])
                orders = targets._family_stock_orders() | lines.order_id.filtered("family_grant_id")
                orders._family_lock()
                if self.filtered(lambda m: m.state == "done") and self._family_credited_orders(orders):
                    raise UserError(_("Cannot attach completed stock moves to a credited family sale."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_stock_credit(self):
        self._family_stock_guard()


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    @api.model_create_multi
    def create(self, vals_list):
        moves = self.env["stock.move"].browse([v["move_id"] for v in vals_list if v.get("move_id")])
        moves._family_stock_guard()
        return super().create(vals_list)

    def write(self, vals):
        if DETAIL_FIELDS.intersection(vals):
            self.check_access("write")
            moves = self.move_id
            if vals.get("move_id"):
                moves |= self.env["stock.move"].browse(vals["move_id"])
            moves._family_stock_guard()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_stock_credit(self):
        self.move_id._family_stock_guard()
