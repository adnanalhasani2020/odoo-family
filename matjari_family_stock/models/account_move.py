from odoo import models, _
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class AccountMove(models.Model):
    _inherit = "account.move"

    def _family_validate_credit_line(self, sale_line, quantity):
        if sale_line.product_id.type == "service":
            return super()._family_validate_credit_line(sale_line, quantity)
        line = sale_line.sudo()
        line.ensure_one()
        product = line.product_id
        order = line.order_id
        unit = line.product_uom_id
        # Deliberately exclude tracking, dropship, multi-company and exchanges
        # until those native workflows have their own integration tests.
        if product.tracking not in (False, "none"):
            raise ValidationError(_("Tracked products require a reviewed return workflow."))
        delivered = line.move_ids.filtered(lambda m: m.state == "done"
            and m.location_dest_id.usage == "customer"
            and m.location_id.usage == "internal"
            and not m.origin_returned_move_id)
        if not delivered:
            raise ValidationError(_("Completed original delivery required."))
        done_returns = self.env["stock.move"].sudo().search([
            ("origin_returned_move_id", "in", delivered.ids), ("state", "=", "done")])
        if (line.move_ids.filtered(lambda m: m.state == "done"
                and (m.location_id.usage == "customer" or m.location_dest_id.usage == "customer"))
                - delivered - done_returns):
            raise ValidationError(_("Unsupported customer movement on this sale line."))
        def valid(move):
            return (move.company_id == order.company_id
                    and move.product_id == product and move.picking_id
                    and move.picking_id.state == "done" and move.quantity > 0
                    and move.uom_id == unit)
        if any(not valid(move) or move.sale_line_id != line for move in delivered):
            raise ValidationError(_("Delivery does not match the original family sale."))
        total_delivered = sum(delivered.mapped("quantity"))
        if float_compare(total_delivered, line.product_uom_qty, precision_digits=6):
            raise ValidationError(_("Only fully delivered sale lines are supported."))
        total_returned = 0.0
        for origin in delivered:
            returns = done_returns.filtered(lambda m: m.origin_returned_move_id == origin)
            if any(not valid(move) or move.location_id != origin.location_dest_id
                    or move.location_dest_id.usage != "internal"
                    or move.sale_line_id not in (line, self.env["sale.order.line"])
                    or move.returned_move_ids.filtered(lambda child: child.state != "cancel")
                    for move in returns):
                raise ValidationError(_("Return must be a completed direct customer return, not an exchange."))
            returned = sum(returns.mapped("quantity"))
            if float_compare(returned, origin.quantity, precision_digits=6) > 0:
                raise ValidationError(_("Return quantity exceeds the original delivery."))
            total_returned += returned
        if float_compare(quantity, total_returned, precision_digits=6) > 0:
            raise ValidationError(_("Credit quantity exceeds the physically returned quantity."))
