"""Use native pos_stock operations; never maintain a second inventory."""
from collections import defaultdict

from odoo import models, _
from odoo.exceptions import ValidationError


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
            if product.uom_id.compare(available, quantity) < 0:
                raise ValidationError(_("Insufficient available stock for family purchase."))

    def _family_pos_stock_evidence(self, returning=False, source=None, destination=None):
        """Only direct, completed and exactly matching native stock movements."""
        self.ensure_one()
        goods = self.lines.filtered(lambda l: l.product_id.type != "service")
        if not goods:
            if self.picking_ids:
                raise ValidationError(_("Unexpected stock movement for a service-only order."))
            return
        if (self.shipping_date or any(l.product_id.type != "consu"
                or not l.product_id.is_storable or l.product_id.tracking
                or l.pack_lot_ids or l.attribute_value_ids for l in goods)):
            raise ValidationError(_("Only immediate untracked goods are supported."))
        src_usage, dest_usage = ("customer", "internal") if returning else ("internal", "customer")
        pickings = self.picking_ids
        if not pickings or any(p.state != "done" or p.company_id != self.company_id
                or p.pos_order_id != self or p.pos_session_id != self.session_id
                or p.location_id.usage != src_usage or p.location_dest_id.usage != dest_usage
                or (source and p.location_id != source)
                or (destination and p.location_dest_id != destination)
                for p in pickings):
            raise ValidationError(_("Native stock operation must be completed in the original locations."))
        expected, actual = defaultdict(float), defaultdict(float)
        for line in goods:
            expected[line.product_id] += -line.qty if returning else line.qty
        for move in pickings.move_ids:
            product = move.product_id
            if (move.state != "done" or product not in expected or move.uom_id != product.uom_id
                    or move.company_id != self.company_id
                    or move.location_id != move.picking_id.location_id
                    or move.location_dest_id != move.picking_id.location_dest_id
                    or move.origin_returned_move_id or move.quantity <= 0
                    or not move.move_line_ids):
                raise ValidationError(_("Native movement does not match the family order."))
            for detail in move.move_line_ids:
                if (detail.product_id != product or detail.company_id != self.company_id
                        or detail.uom_id != product.uom_id or detail.quantity <= 0
                        or detail.location_id != move.location_id
                        or detail.location_dest_id != move.location_dest_id
                        or detail.lot_id or detail.lot_name or detail.owner_id
                        or detail.package_id or detail.result_package_id):
                    raise ValidationError(_("Unsupported or mismatched stock detail."))
            if product.uom_id.compare(sum(move.move_line_ids.mapped("quantity")), move.quantity):
                raise ValidationError(_("Stock detail quantity does not match the completed movement."))
            actual[product] += move.quantity
        if set(expected) != set(actual) or any(product.uom_id.compare(qty, actual[product])
                for product, qty in expected.items()):
            raise ValidationError(_("Stock quantities do not match the approved family order."))

    def _family_pos_validate_delivery(self):
        super()._family_pos_validate_delivery()
        self._family_pos_stock_evidence()

    def _family_pos_validate_refund_products(self, previous):
        self.ensure_one()
        if all(l.product_id.type == "service" for l in self.lines):
            return super()._family_pos_validate_refund_products(previous)
        self._family_pos_stock_evidence()
        original = self.picking_ids
        if len(original) != 1 or self.config_id.current_session_id.update_stock_at_closing:
            raise ValidationError(_("Only immediate returns to the original stock location are supported."))
        for refund in previous:
            refund._family_pos_stock_evidence(True, original.location_dest_id, original.location_id)

    def _family_pos_validate_refund_delivery(self, refund):
        super()._family_pos_validate_refund_delivery(refund)
        if any(l.product_id.type != "service" for l in refund.lines):
            original = self.picking_ids
            if len(original) != 1:
                raise ValidationError(_("Original direct delivery required."))
            refund._family_pos_stock_evidence(True, original.location_dest_id, original.location_id)
        else:
            refund._family_pos_stock_evidence()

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
