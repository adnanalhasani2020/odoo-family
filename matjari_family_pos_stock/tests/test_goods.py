from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.addons.point_of_sale.tests.common import CommonPosTest


@tagged("post_install", "-at_install")
class TestFamilyPosGoods(CommonPosTest):
    def _exercise_goods(self, partial=False, tracking=False):
        users = self.env["res.users"]
        owner = users.create({"name": "Goods sponsor", "login": "family-pos-goods-owner"})
        buyer = users.create({"name": "Goods buyer", "login": "family-pos-goods-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000181", "sms")
        identity._bind(buyer, "+967700000182", "sms")
        config = self.pos_config_usd
        config.write({"payment_method_ids": [(6, 0, self.credit_payment_method.ids)]})
        company = config.company_id
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", company.id)], limit=1)
        config.picking_type_id = warehouse.pos_type_id
        config.open_ui()
        config.current_session_id.set_opening_control(0, "")
        config.current_session_id.update_stock_at_closing = False
        source = config.picking_type_id.default_location_src_id
        product = self.env["product.product"].with_company(company).create({
            "name": "Family POS goods", "type": "consu", "is_storable": True,
            "available_in_pos": True, "list_price": 20, "taxes_id": [(5, 0, 0)]})
        quant = self.env["stock.quant"].with_company(company)
        lots = self.env["stock.lot"]
        if tracking:
            product.tracking = tracking
            config.picking_type_id.use_existing_lots = True
            for i in range(5 if tracking == "serial" else 1):
                lot = lots.create({"name": "POS-%s-%s" % (tracking, i),
                                   "product_id": product.id, "company_id": company.id})
                lots |= lot
                quant._update_available_quantity(product, source, 1 if tracking == "serial" else 5, lot_id=lot)
        else:
            quant._update_available_quantity(product, source, 5)
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("POS goods")
        mid = family.with_user(owner)._invite(fid, "+967700000182")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].sudo().with_company(company).create({
            "company_id": company.id, "sponsor_id": owner.id, "approved": True})
        now = fields.Datetime.now()
        gid = self.env["matjari.family.grant"].with_user(owner)._configure(
            mid, scope.id, str(now - timedelta(hours=1)), str(now + timedelta(days=1)),
            200, "allow", product.ids)
        grant = self.env["matjari.family.grant"].sudo().browse(gid)
        if tracking == "serial":
            lines = [{"product_id": product.id, "qty": 1,
                      "pack_lot_ids": [Command.create({"lot_name": lot.name})]} for lot in lots[:2]]
        else:
            line = {"product_id": product.id, "qty": 2}
            if tracking:
                line["pack_lot_ids"] = [Command.create({"lot_name": lots.name})]
            lines = [line]
        order, _ = self.create_backend_pos_order({
            "pos_config": config, "order_data": {"partner_id": owner.partner_id.id},
            "line_data": lines})
        if tracking:
            pack = order.lines[:1].pack_lot_ids
            original_name = pack.lot_name
            pack.lot_name = "unknown-lot"
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                order.action_family_pos_prepare(gid)
            pack.lot_name = original_name
            if tracking == "serial":
                duplicate = order.lines[-1:].pack_lot_ids
                original_second = duplicate.lot_name
                duplicate.lot_name = original_name
                with self.assertRaises(ValidationError), self.env.cr.savepoint():
                    order.action_family_pos_prepare(gid)
                duplicate.lot_name = original_second
        info = order.action_family_pos_prepare(gid)
        member = self.env["pos.order"].with_user(buyer)
        preview = member._family_pos_consent(order.id, info["code"])
        if tracking:
            self.assertTrue(all(row["lot_id"] in lots.ids for row in preview["lines"]))
            with self.assertRaises(UserError), self.env.cr.savepoint():
                order.lines[:1].pack_lot_ids.write({"lot_name": "substituted"})
        member._family_pos_consent(order.id, info["code"], preview["digest"])
        self.assertEqual(quant._get_available_quantity(product, source), 5)
        # A competing native stock reduction after consent must be detected
        # before any financial commitment; restore synthetic fixture afterwards.
        if not tracking:
            quant._update_available_quantity(product, source, -4)
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                order.action_family_pos_finalize()
            self.assertFalse(order.payment_ids)
            self.assertFalse(order.account_move)
            self.assertEqual(grant._used(), 0)
            quant._update_available_quantity(product, source, 4)
        order.action_family_pos_finalize()
        self.assertEqual(order.picking_ids.state, "done")
        self.assertEqual(order.picking_ids.move_ids.quantity, 2)
        self.assertEqual(quant._get_available_quantity(product, source), 3)
        self.assertEqual(order.account_move.state, "posted")
        self.assertEqual(grant._used(), order.amount_total)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            order.picking_ids.move_ids.write({"quantity": 1})
        # A second draft cannot be prepared when requested stock is unavailable.
        second, _ = self.create_backend_pos_order({
            "pos_config": config, "order_data": {"partner_id": owner.partner_id.id},
            "line_data": [{"product_id": product.id, "qty": 4}]})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            second.action_family_pos_prepare(gid)
        self.assertFalse(second.family_pos_status)
        self.assertFalse(second.payment_ids)

        total = order.amount_total
        if partial:
            items = [{"line_id": order.lines[:1].id, "quantity": 1}]
            first = order.action_family_pos_partial_refund("goods-refund-0001", items)
            first_order = self.env["pos.order"].browse(first["id"])
            self.assertEqual(first_order.picking_ids.state, "done")
            self.assertEqual(quant._get_available_quantity(product, source), 4)
            self.assertEqual(grant._used(), total / 2)
            self.assertEqual(order.action_family_pos_partial_refund("goods-refund-0001", items), first)
            remaining = [{"line_id": order.lines[-1:].id, "quantity": 1}]
            result = order.action_family_pos_partial_refund("goods-refund-0002", remaining)
        else:
            result = order.action_family_pos_full_refund()
        refund = self.env["pos.order"].browse(result["id"])
        self.assertEqual(refund.picking_ids.state, "done")
        self.assertEqual(refund.picking_ids.location_dest_id, source)
        self.assertEqual(refund.account_move.state, "posted")
        self.assertEqual(refund.account_move.reversed_entry_id, order.account_move)
        self.assertEqual(quant._get_available_quantity(product, source), 5)
        self.assertEqual(grant._used(), 0)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            refund.picking_ids.move_line_ids.write({"quantity": 3})

    def test_native_immediate_goods_delivery_and_full_refund(self):
        self._exercise_goods()

    def test_native_immediate_goods_delivery_and_partial_refund(self):
        self._exercise_goods(partial=True)

    def test_native_lot_partial_refund(self):
        self._exercise_goods(partial=True, tracking="lot")

    def test_native_serial_partial_refund(self):
        self._exercise_goods(partial=True, tracking="serial")
