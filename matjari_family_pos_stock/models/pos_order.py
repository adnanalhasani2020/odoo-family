"""Use native pos_stock operations; never maintain a second inventory."""
from collections import defaultdict

from odoo import models, _
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class PosOrder(models.Model):
    _inherit = "pos.order"

    def _family_pos_validate_products(self):
        self.ensure_one()
        goods = self.lines.filtered(lambda l: l.product_id.type != "service")
        if not goods:
            return super()._family_pos_validate_products()
        if (self.shipping_date or self.session_id.update_stock_at_closing
                or self.picking_ids or not self.picking_type_id
                or self.picking_type_id.default_location_src_id.usage != "internal"
                or self.picking_type_id.company_id != self.company_id
                or any(l.product_id.type != "consu" or not l.product_id.is_storable
                    or l.product_id.tracking or l.pack_lot_ids or l.attribute_value_ids
                    or l.product_id.uom_id.is_zero(l.qty)
                    for l in goods)):
            raise ValidationError(_("Family POS goods require immediate direct delivery of untracked stock."))
        quantities = defaultdict(float)
        for line in goods:
            quantities[line.product_id] += line.qty
        source = self.picking_type_id.default_location_src_id
        quant = self.env["stock.quant"].sudo().with_company(self.company_id)
        for product, quantity in quantities.items():
            available = quant._get_available_quantity(product, source)
            if float_compare(available, quantity, precision_rounding=product.uom_id.rounding) < 0:
                raise ValidationError(_("Insufficient available stock for family purchase."))

    def _family_pos_validate_delivery(self):
        self.ensure_one()
        super()._family_pos_validate_delivery()
        goods = self.lines.filtered(lambda l: l.product_id.type != "service")
        if not goods:
            return
        # Native pos_stock may catch a stock validation error and retain a
        # pending picking. Fail the entire purchase rather than settle its cap.
        if not self.picking_ids or any(p.state != "done" or p.company_id != self.company_id
                or p.location_id.usage != "internal" or p.location_dest_id.usage != "customer"
                for p in self.picking_ids):
            raise ValidationError(_("Native stock delivery must be completed before family settlement."))
        expected, delivered = defaultdict(float), defaultdict(float)
        for line in goods:
            expected[line.product_id] += line.qty
        for move in self.picking_ids.move_ids:
            product = move.product_id
            if (move.state != "done" or product not in expected or move.uom_id != product.uom_id
                    or move.company_id != self.company_id or move.origin_returned_move_id
                    or move.location_id.usage != "internal" or move.location_dest_id.usage != "customer"
                    or move.quantity <= 0):
                raise ValidationError(_("Native delivery does not match the family purchase."))
            delivered[product] += move.quantity
        if set(expected) != set(delivered) or any(float_compare(qty, delivered[product],
                precision_rounding=product.uom_id.rounding) for product, qty in expected.items()):
            raise ValidationError(_("Delivered quantities do not match the approved family order."))

    def write(self, vals):
        if {"shipping_date", "picking_type_id", "picking_ids"} & set(vals):
            self._family_pos_guard()
        return super().write(vals)


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def write(self, vals):
        if {"pack_lot_ids", "attribute_value_ids", "combo_parent_id", "combo_line_ids"} & set(vals):
            self.order_id._family_pos_guard()
        return super().write(vals)
