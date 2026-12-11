from collections import defaultdict
import math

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
        # Only native direct deliveries and returns; tracked products must also
        # match exact physical lot/serial records. Never infer tracking from text.
        tracking = product.tracking
        if tracking not in (False, "none", "lot", "serial"):
            raise ValidationError(_("Unsupported product tracking method."))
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
        delivered_serials = set()
        for origin in delivered:
            returns = done_returns.filtered(lambda m: m.origin_returned_move_id == origin)
            if any(not valid(move) or move.location_id != origin.location_dest_id
                    or move.location_dest_id.usage != "internal"
                    or move.sale_line_id not in (line, self.env["sale.order.line"])
                    or move.returned_move_ids.filtered(lambda child: child.state != "cancel")
                    for move in returns):
                raise ValidationError(_("Return must be a completed direct customer return, not an exchange."))
            if tracking in ("lot", "serial"):
                source_lots = self._family_move_lots(origin, product, unit, tracking)
                if tracking == "serial":
                    if delivered_serials.intersection(source_lots):
                        raise ValidationError(_("Serial number delivered more than once."))
                    delivered_serials.update(source_lots)
                returned_lots = defaultdict(float)
                for move in returns:
                    for lot_id, qty in self._family_move_lots(move, product, unit, tracking).items():
                        returned_lots[lot_id] += qty
                        if (lot_id not in source_lots or float_compare(returned_lots[lot_id],
                                source_lots[lot_id], precision_digits=6) > 0):
                            raise ValidationError(_("Returned lot or serial does not match its original delivery."))
            returned = sum(returns.mapped("quantity"))
            if float_compare(returned, origin.quantity, precision_digits=6) > 0:
                raise ValidationError(_("Return quantity exceeds the original delivery."))
            total_returned += returned
        if float_compare(quantity, total_returned, precision_digits=6) > 0:
            raise ValidationError(_("Credit quantity exceeds the physically returned quantity."))


    def _family_move_lots(self, move, product, unit, tracking):
        """Validate native completed detail quantities against the parent move."""
        move.ensure_one()
        quantities = defaultdict(float)
        for detail in move.move_line_ids:
            qty = detail.quantity
            lot = detail.lot_id
            if (not lot or lot.product_id != product
                    or (lot.company_id and lot.company_id != move.company_id)
                    or detail.product_id != product or detail.company_id != move.company_id
                    or detail.uom_id != unit or detail.picking_id != move.picking_id
                    or detail.location_id.usage != move.location_id.usage
                    or detail.location_dest_id.usage != move.location_dest_id.usage
                    or not math.isfinite(qty) or qty <= 0):
                raise ValidationError(_("Incomplete or mismatched lot/serial movement evidence."))
            if (move.location_id.usage == "customer" and detail.location_id != move.location_id
                    or move.location_dest_id.usage == "customer" and detail.location_dest_id != move.location_dest_id):
                raise ValidationError(_("Customer location does not match tracked movement."))
            quantities[lot.id] += qty
            if tracking == "serial" and (float_compare(qty, 1, precision_digits=6)
                    or float_compare(quantities[lot.id], 1, precision_digits=6)):
                raise ValidationError(_("A unique serial must represent exactly one unit."))
        if not quantities or float_compare(sum(quantities.values()), move.quantity, precision_digits=6):
            raise ValidationError(_("Tracked detail quantities do not match the completed movement."))
        return dict(quantities)
