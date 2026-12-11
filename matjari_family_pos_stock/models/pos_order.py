"""Use native pos_stock operations; never maintain a second inventory."""
from collections import defaultdict
import hashlib
import json

from odoo import api, models, _
from odoo.exceptions import ValidationError


class PosOrder(models.Model):
    _inherit = "pos.order"

    def _family_pos_line_stock_keys(self, lines, returning=False):
        """One existing lot per line; each serial is a separate quantity-one line."""
        self.ensure_one()
        result = defaultdict(float)
        lots = self.env["stock.lot"].sudo()
        for line in lines:
            product = line.product_id
            quantity = -line.qty if returning else line.qty
            if quantity <= 0 or product.uom_id.is_zero(quantity):
                raise ValidationError(_("Positive stock quantity required."))
            if not product.tracking:
                if line.pack_lot_ids:
                    raise ValidationError(_("Unexpected lot on an untracked product."))
                result[(product, lots)] += quantity
                continue
            if product.tracking not in ("lot", "serial") or len(line.pack_lot_ids) != 1:
                raise ValidationError(_("Select one existing lot or serial per order line."))
            name = line.pack_lot_ids.lot_name
            lot = lots.search([("name", "=", name), ("product_id", "=", product.id),
                               ("company_id", "in", [False, self.company_id.id])], limit=2)
            if not name or len(lot) != 1:
                raise ValidationError(_("Existing unambiguous lot or serial required."))
            key = (product, lot)
            if product.tracking == "serial" and (quantity != 1 or key in result):
                raise ValidationError(_("Each serial must appear once with quantity one."))
            result[key] += quantity
        return result

    def _family_pos_snapshot(self):
        summary, digest = super()._family_pos_snapshot()
        goods = self.lines.filtered(lambda l: l.product_id.type != "service")
        tracked = goods.filtered(lambda l: l.product_id.tracking)
        if goods:
            identity = []
            for line in tracked.sorted("id"):
                keys = self._family_pos_line_stock_keys(line)
                lot = next(iter(keys))[1]
                identity.append({"id": line.id, "lot_id": lot.id, "lot_name": lot.name})
            by_id = {row["id"]: row for row in identity}
            for row in summary["lines"]:
                if row["id"] in by_id:
                    row.update({"lot_id": by_id[row["id"]]["lot_id"],
                                "lot_name": by_id[row["id"]]["lot_name"]})
            source = self.picking_type_id.default_location_src_id
            destination = (self.partner_id.property_stock_customer
                           or self.picking_type_id.default_location_dest_id)
            digest = hashlib.sha256(json.dumps({"base": digest, "lots": identity,
                "source": source.id, "destination": destination.id,
                "operation_type": self.picking_type_id.id},
                sort_keys=True).encode()).hexdigest()
        return summary, digest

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
                    or l.attribute_value_ids
                    or l.product_id.uom_id.is_zero(l.qty)
                    for l in goods)):
            raise ValidationError(_("Family POS goods require immediate direct delivery of supported stock."))
        if goods.filtered(lambda l: l.product_id.tracking) and not self.picking_type_id.use_existing_lots:
            raise ValidationError(_("Enable existing lots on the native POS operation type."))
        quantities = self._family_pos_line_stock_keys(goods)
        source = self.picking_type_id.default_location_src_id
        quant = self.env["stock.quant"].sudo().with_company(self.company_id)
        for (product, lot), quantity in quantities.items():
            available = quant._get_available_quantity(product, source, lot_id=lot, strict=True)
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
                or not l.product_id.is_storable
                or l.attribute_value_ids for l in goods)):
            raise ValidationError(_("Only immediate supported goods are allowed."))
        src_usage, dest_usage = ("customer", "internal") if returning else ("internal", "customer")
        pickings = self.picking_ids
        if not pickings or any(p.state != "done" or p.company_id != self.company_id
                or p.pos_order_id != self or p.pos_session_id != self.session_id
                or p.location_id.usage != src_usage or p.location_dest_id.usage != dest_usage
                or (source and p.location_id != source)
                or (destination and p.location_dest_id != destination)
                for p in pickings):
            raise ValidationError(_("Native stock operation must be completed in the original locations."))
        expected, actual = self._family_pos_line_stock_keys(goods, returning), defaultdict(float)
        products = {key[0] for key in expected}
        for move in pickings.move_ids:
            product = move.product_id
            if (move.state != "done" or product not in products or move.uom_id != product.uom_id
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
                        or detail.owner_id
                        or detail.package_id or detail.result_package_id):
                    raise ValidationError(_("Unsupported or mismatched stock detail."))
                key = (product, detail.lot_id.sudo())
                if key not in expected or (product.tracking == "serial"
                        and (detail.quantity != 1 or key in actual)):
                    raise ValidationError(_("Native lot or serial differs from the approved line."))
                actual[key] += detail.quantity
            if product.uom_id.compare(sum(move.move_line_ids.mapped("quantity")), move.quantity):
                raise ValidationError(_("Stock detail quantity does not match the completed movement."))
        if set(expected) != set(actual) or any(key[0].uom_id.compare(qty, actual[key])
                for key, qty in expected.items()):
            raise ValidationError(_("Stock quantities do not match the approved family order."))

    def _family_pos_validate_delivery(self):
        super()._family_pos_validate_delivery()
        source = self.picking_type_id.default_location_src_id
        destination = (self.partner_id.property_stock_customer
                       or self.picking_type_id.default_location_dest_id)
        self._family_pos_stock_evidence(source=source, destination=destination)
        # Native POS may force quantities; never settle if its own operation
        # leaves a negative balance on the exact approved stock dimensions.
        goods = self.lines.filtered(lambda l: l.product_id.type != "service")
        quant = self.env["stock.quant"].sudo().with_company(self.company_id)
        for product, lot in self._family_pos_line_stock_keys(goods):
            available = quant._get_available_quantity(product, source, lot_id=lot,
                                                       strict=True, allow_negative=True)
            if product.uom_id.compare(available, 0) < 0:
                raise ValidationError(_("Native delivery left insufficient stock."))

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
            # Match each returned tracked line against its own source line,
            # not merely another line of the same product.
            for line in refund.lines.filtered(lambda l: l.product_id.tracking):
                returned = refund._family_pos_line_stock_keys(line, True)
                sold = self._family_pos_line_stock_keys(line.refunded_orderline_id)
                if set(returned) != set(sold):
                    raise ValidationError(_("Returned lot or serial differs from the original line."))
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


class PosPackOperationLot(models.Model):
    _inherit = "pos.pack.operation.lot"

    @api.model_create_multi
    def create(self, vals_list):
        default = self.default_get(["pos_order_line_id"]).get("pos_order_line_id")
        lines = self.env["pos.order.line"].browse([
            v.get("pos_order_line_id", default) for v in vals_list if v.get("pos_order_line_id", default)])
        lines.order_id._family_pos_guard()
        records = super().create(vals_list)
        records.order_id._family_pos_guard()
        return records

    def write(self, vals):
        if {"lot_name", "pos_order_line_id", "order_id", "product_id"} & set(vals):
            self.check_access("write")
            orders = self.order_id | self.env["pos.order.line"].browse(vals.get("pos_order_line_id") or []).order_id
            orders |= self.env["pos.order"].browse(vals.get("order_id") or [])
            orders._family_pos_guard()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos_lot(self):
        self.order_id._family_pos_guard()
