from datetime import timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestFamilyStockEvidence(TransactionCase):
    def _exercise_return(self, tracking=False):
        users = self.env["res.users"]
        owner = users.create({"name": "Stock owner", "login": "family-stock-owner"})
        buyer = users.create({"name": "Stock buyer", "login": "family-stock-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000101", "sms")
        identity._bind(buyer, "+967700000102", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Stock")
        mid = family.with_user(owner)._invite(fid, "+967700000102")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        product = self.env["product.product"].create({
            "name": "Family goods", "type": "consu", "list_price": 10,
            "taxes_id": [(5, 0, 0)]})
        quantity = 5 if tracking != "serial" else 2
        returned_quantity = 2 if tracking != "serial" else 1
        if tracking:
            product.write({"is_storable": True, "tracking": tracking})
            warehouse = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
            for i in range(quantity if tracking == "serial" else 1):
                lot = self.env["stock.lot"].create({
                    "name": "Family-%s-%s" % (tracking, i), "product_id": product.id,
                    "company_id": self.env.company.id})
                self.env["stock.quant"]._update_available_quantity(
                    product, warehouse.lot_stock_id, 1 if tracking == "serial" else quantity, lot_id=lot)
        self.assertEqual(product.tracking, tracking)
        now = fields.Datetime.now()
        gid = self.env["matjari.family.grant"].with_user(owner)._configure(
            mid, scope.id, str(now - timedelta(hours=1)), str(now + timedelta(days=1)),
            1000, "allow", product.ids)
        orders = self.env["sale.order"].with_user(buyer)
        quote = orders._family_quote(gid, "stock-evidence-0001",
            [{"product_id": product.id, "quantity": quantity}])
        order = self.env["sale.order"].browse(quote["id"])
        order.action_confirm()
        line = order.order_line
        validator = self.env["account.move"]
        with self.assertRaises(ValidationError):
            validator._family_validate_credit_line(line, 1)
        delivery = order.picking_ids.filtered(lambda p: p.picking_type_code == "outgoing")
        self.assertEqual(len(delivery), 1)
        delivery.action_assign()
        if tracking:
            delivery.move_ids.picked = True
        else:
            delivery.move_ids.write({"quantity": quantity, "picked": True})
        delivery.button_validate()
        self.assertEqual(delivery.state, "done")
        with self.assertRaises(ValidationError):
            validator._family_validate_credit_line(line, 1)
        returned = delivery._create_return()
        returned.move_ids.product_uom_qty = returned_quantity
        returned.action_assign()
        # An assigned return does not constitute completed physical evidence.
        with self.assertRaises(ValidationError):
            validator._family_validate_credit_line(line, 1)
        if tracking:
            returned.move_ids.picked = True
        else:
            returned.move_ids.write({"quantity": returned_quantity, "picked": True})
        returned.button_validate()
        self.assertEqual(returned.state, "done")
        validator._family_validate_credit_line(line, 1)
        validator._family_validate_credit_line(line, returned_quantity)
        with self.assertRaises(ValidationError):
            validator._family_validate_credit_line(line, returned_quantity + 1)
        if tracking:
            # Fault injection confined to this rolled-back test database.
            # A historical move with the right quantity but a different lot
            # must never restore the family cap.
            detail = returned.move_ids.move_line_ids[:1]
            self.assertTrue(detail.lot_id)
            original_lot = detail.lot_id
            wrong_lot = self.env["stock.lot"].create({
                "name": "Unrelated-%s" % tracking, "product_id": product.id,
                "company_id": self.env.company.id})
            detail.flush_recordset(["lot_id"])
            self.env.cr.execute("UPDATE stock_move_line SET lot_id = %s WHERE id = %s",
                                [wrong_lot.id, detail.id])
            detail.invalidate_recordset(["lot_id"])
            try:
                with self.assertRaisesRegex(ValidationError, "Returned lot or serial"):
                    validator._family_validate_credit_line(line, 1)
            finally:
                self.env.cr.execute("UPDATE stock_move_line SET lot_id = %s WHERE id = %s",
                                    [original_lot.id, detail.id])
                detail.invalidate_recordset(["lot_id"])
            validator._family_validate_credit_line(line, returned_quantity)
        # Evidence validation itself never changes the financial commitment.
        self.assertEqual(order.family_grant_id._used(), order.amount_total)

    def test_native_delivery_and_partial_return_evidence(self):
        self._exercise_return()

    def test_lot_delivery_and_partial_return_evidence(self):
        self._exercise_return("lot")

    def test_serial_delivery_and_partial_return_evidence(self):
        self._exercise_return("serial")
