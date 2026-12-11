"""Freeze completed native stock evidence of committed family POS orders."""
from odoo import api, models, _
from odoo.exceptions import UserError

PICKING_FIELDS = {"pos_order_id", "pos_session_id", "state", "location_id", "location_dest_id",
                  "company_id", "move_ids", "move_line_ids", "picking_type_id", "partner_id"}
MOVE_FIELDS = {"picking_id", "state", "quantity", "product_uom_qty", "uom_id", "product_id",
               "location_id", "location_dest_id", "company_id", "origin_returned_move_id",
               "move_line_ids", "returned_move_ids"}
DETAIL_FIELDS = {"move_id", "picking_id", "quantity", "uom_id", "product_id", "lot_id", "lot_name",
                 "location_id", "location_dest_id", "company_id", "owner_id", "package_id",
                 "result_package_id", "quant_id"}


def guard_orders(orders):
    orders = orders.sudo()
    # Filter first so normal stock operations do not lock unrelated POS orders.
    linked = orders.filtered("family_pos_status")
    linked._family_pos_lock()
    if linked.filtered(lambda o: o.family_pos_status == "committed"):
        raise UserError(_("Committed family POS stock evidence requires the dedicated correction workflow."))


class StockPicking(models.Model):
    _inherit = "stock.picking"

    @api.model_create_multi
    def create(self, vals_list):
        orders = self.env["pos.order"].browse([v["pos_order_id"] for v in vals_list if v.get("pos_order_id")])
        guard_orders(orders)
        records = super().create(vals_list)
        guard_orders(records.sudo().pos_order_id)
        return records

    def write(self, vals):
        if PICKING_FIELDS.intersection(vals):
            self.check_access("write")
            guard_orders(self.sudo().pos_order_id | self.env["pos.order"].sudo().browse(vals.get("pos_order_id") or []))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos_stock(self):
        guard_orders(self.sudo().pos_order_id)


class StockMove(models.Model):
    _inherit = "stock.move"

    def _family_pos_stock_guard(self):
        moves = self.sudo()
        guard_orders(moves.picking_id.pos_order_id | moves.origin_returned_move_id.picking_id.pos_order_id)

    @api.model_create_multi
    def create(self, vals_list):
        guard_orders(self.env["stock.picking"].sudo().browse(
            [v["picking_id"] for v in vals_list if v.get("picking_id")]).pos_order_id)
        self.browse([v["origin_returned_move_id"] for v in vals_list
                     if v.get("origin_returned_move_id")])._family_pos_stock_guard()
        records = super().create(vals_list)
        records._family_pos_stock_guard()
        return records

    def write(self, vals):
        if MOVE_FIELDS.intersection(vals):
            self.check_access("write")
            self._family_pos_stock_guard()
            self.browse(vals.get("origin_returned_move_id") or [])._family_pos_stock_guard()
            guard_orders(self.env["stock.picking"].sudo().browse(vals.get("picking_id") or []).pos_order_id)
        return super().write(vals)

    def _action_done(self, cancel_backorder=False):
        self._family_pos_stock_guard()
        return super()._action_done(cancel_backorder=cancel_backorder)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos_stock(self):
        self._family_pos_stock_guard()


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    @api.model_create_multi
    def create(self, vals_list):
        self.env["stock.move"].browse([v["move_id"] for v in vals_list
            if v.get("move_id")])._family_pos_stock_guard()
        guard_orders(self.env["stock.picking"].sudo().browse(
            [v["picking_id"] for v in vals_list if v.get("picking_id")]).pos_order_id)
        records = super().create(vals_list)
        records.move_id._family_pos_stock_guard()
        guard_orders(records.sudo().picking_id.pos_order_id)
        return records

    def write(self, vals):
        if DETAIL_FIELDS.intersection(vals):
            self.check_access("write")
            (self.move_id | self.env["stock.move"].browse(vals.get("move_id") or []))._family_pos_stock_guard()
            guard_orders(self.sudo().picking_id.pos_order_id |
                self.env["stock.picking"].sudo().browse(vals.get("picking_id") or []).pos_order_id)
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos_stock(self):
        self.move_id._family_pos_stock_guard()
        guard_orders(self.sudo().picking_id.pos_order_id)
