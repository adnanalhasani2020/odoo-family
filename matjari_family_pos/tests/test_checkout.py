from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.addons.point_of_sale.tests.common import CommonPosTest


@tagged("post_install", "-at_install")
class TestFamilyPosCheckout(CommonPosTest):
    def _fixture(self):
        users = self.env["res.users"]
        owner = users.create({"name": "POS family owner", "login": "pos-family-owner"})
        buyer = users.create({"name": "POS family buyer", "login": "pos-family-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000061", "sms")
        identity._bind(buyer, "+967700000062", "sms")
        config = self.pos_config_usd
        config.write({"payment_method_ids": [(6, 0, self.credit_payment_method.ids)]})
        config.open_ui()
        config.current_session_id.set_opening_control(0, "")
        company = config.company_id
        product = self.env["product.product"].create({
            "name": "Family POS service", "type": "service", "available_in_pos": True,
            "list_price": 20, "taxes_id": [(5, 0, 0)]})
        families = self.env["matjari.family"]
        fid = families.with_user(owner)._create_family("POS family")
        mid = families.with_user(owner)._invite(fid, "+967700000062")
        families.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].sudo().with_company(company).create({
            "company_id": company.id, "sponsor_id": owner.id, "approved": True})
        now = fields.Datetime.now()
        gid = self.env["matjari.family.grant"].with_user(owner)._configure(
            mid, scope.id, str(now - timedelta(hours=1)), str(now + timedelta(days=1)),
            100, "allow", product.ids)
        order, _refund = self.create_backend_pos_order({
            "pos_config": config, "order_data": {"partner_id": owner.partner_id.id},
            "line_data": [{"product_id": product.id, "qty": 2}]})
        return owner, buyer, self.env["matjari.family.grant"].sudo().browse(gid), order

    def test_consent_and_native_payment(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        member = self.env["pos.order"].with_user(buyer)
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_user(owner)._family_pos_consent(order.id, info["code"])
        preview = member._family_pos_consent(order.id, info["code"])
        self.assertFalse(preview["reserved"])
        self.assertEqual(grant._used(), 0)
        with self.assertRaises(ValidationError):
            order.action_family_pos_finalize()
        with self.assertRaises(ValidationError):
            member._family_pos_consent(order.id, info["code"], "wrong")
        with self.assertRaises(UserError):
            order.lines.write({"price_unit": 1})
        member._family_pos_consent(order.id, info["code"], preview["digest"])
        order.action_family_pos_finalize()
        self.assertIn(order.state, ("paid", "done"))
        self.assertEqual(order.account_move.state, "posted")
        self.assertEqual(order.partner_id, owner.partner_id)
        self.assertEqual(len(order.payment_ids), 1)
        self.assertEqual(order.payment_ids.payment_method_id.type, "pay_later")
        self.assertEqual(grant._used(), order.amount_total)
        order.action_family_pos_finalize()
        self.assertEqual(len(order.payment_ids), 1)

    def test_cancel_pending(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        order.action_family_pos_abort()
        self.assertEqual(order.state, "cancel")
        self.assertEqual(grant._used(), 0)
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_user(buyer)._family_pos_consent(order.id, info["code"])

    def test_decline_and_history(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        member = self.env["pos.order"].with_user(buyer)
        sponsor = self.env["pos.order"].with_user(owner)
        with self.assertRaises(AccessError):
            sponsor._family_pos_decline(order.id, info["code"])
        preview = member._family_pos_consent(order.id, info["code"])
        member._family_pos_consent(order.id, info["code"], preview["digest"])
        self.assertEqual(member._family_pos_decline(order.id, info["code"])["state"], "declined")
        self.assertEqual(grant._used(), 0)
        self.assertEqual(member._family_pos_history()["rows"][0]["state"], "declined")
        self.assertEqual(sponsor._family_pos_history()["rows"][0]["id"], order.id)
        self.assertNotIn("code", member._family_pos_history()["rows"][0])
        with self.assertRaises(AccessError):
            member._family_pos_consent(order.id, info["code"])
        with self.assertRaises(ValidationError):
            order.action_family_pos_finalize()
        order.action_family_pos_abort()
        self.assertEqual(order.state, "cancel")

    def test_linked_order_refund_is_blocked(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        member = self.env["pos.order"].with_user(buyer)
        preview = member._family_pos_consent(order.id, info["code"])
        member._family_pos_consent(order.id, info["code"], preview["digest"])
        order.action_family_pos_finalize()
        with self.assertRaises(UserError):
            order.refund()
        with self.assertRaises(UserError):
            self.env["pos.order.line"]._family_guard_refund_sources(order.lines)
        self.assertEqual(grant._used(), order.amount_total)

    def test_invoice_correction_guard(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        member = self.env["pos.order"].with_user(buyer)
        preview = member._family_pos_consent(order.id, info["code"])
        member._family_pos_consent(order.id, info["code"], preview["digest"])
        order.action_family_pos_finalize()
        invoice = order.account_move
        with self.assertRaises(UserError):
            invoice.button_draft()
        with self.assertRaises(UserError):
            invoice._reverse_moves()
        with self.assertRaises(UserError):
            invoice.invoice_line_ids.filtered(lambda l: l.display_type == "product").write({"price_unit": 1})
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(grant._used(), order.amount_total)

    def test_rotate_pending_challenge(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        refreshed = order.action_family_pos_refresh_challenge()
        self.assertNotEqual(info["code"], refreshed["code"])
        member = self.env["pos.order"].with_user(buyer)
        with self.assertRaises(AccessError):
            member._family_pos_consent(order.id, info["code"])
        preview = member._family_pos_consent(order.id, refreshed["code"])
        member._family_pos_consent(order.id, refreshed["code"], preview["digest"])
        with self.assertRaises(ValidationError):
            order.action_family_pos_refresh_challenge()
        self.assertEqual(grant._used(), 0)

    def test_full_native_service_refund(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        member = self.env["pos.order"].with_user(buyer)
        preview = member._family_pos_consent(order.id, info["code"])
        member._family_pos_consent(order.id, info["code"], preview["digest"])
        order.action_family_pos_finalize()
        total = order.amount_total
        self.assertEqual(grant._used(), total)
        with self.assertRaises(AccessError):
            order.with_user(buyer).action_family_pos_full_refund()
        result = order.action_family_pos_full_refund()
        refund = self.env["pos.order"].browse(result["id"])
        self.assertEqual(refund.family_pos_refund_of_id, order)
        self.assertEqual(order.family_pos_refund_id, refund)
        self.assertEqual(refund.amount_total, -total)
        self.assertEqual(refund.account_move.state, "posted")
        self.assertEqual(refund.account_move.move_type, "out_refund")
        self.assertEqual(refund.account_move.reversed_entry_id, order.account_move)
        self.assertEqual(grant._used(), 0)
        self.assertEqual(order.action_family_pos_full_refund(), result)
        with self.assertRaises(ValidationError):
            refund.action_family_pos_full_refund()
        with self.assertRaises(UserError):
            refund.account_move.button_draft()
        self.assertEqual(order.account_move.state, "posted")
        states = {row["id"]: row["state"] for row in member._family_pos_history()["rows"]}
        self.assertEqual(states[order.id], "refunded")
        self.assertEqual(states[refund.id], "refund_committed")

    def test_partial_native_service_refunds_and_idempotency(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        member = self.env["pos.order"].with_user(buyer)
        preview = member._family_pos_consent(order.id, info["code"])
        member._family_pos_consent(order.id, info["code"], preview["digest"])
        order.action_family_pos_finalize()
        total = order.amount_total
        line = order.lines
        items = [{"line_id": line.id, "quantity": 1}]
        first = order.action_family_pos_partial_refund("partial-refund-0001", items)
        note = self.env["account.move"].browse(first["invoice_id"])
        self.assertEqual(note.state, "posted")
        self.assertEqual(note.amount_total, total / 2)
        self.assertEqual(grant._used(), total / 2)
        self.assertEqual(order.action_family_pos_partial_refund("partial-refund-0001", items), first)
        with self.assertRaises(ValidationError):
            order.action_family_pos_partial_refund("partial-refund-0001", [{"line_id": line.id, "quantity": 2}])
        with self.assertRaises(ValidationError):
            order.action_family_pos_partial_refund("partial-refund-0002", [{"line_id": line.id, "quantity": 2}])
        with self.assertRaises(ValidationError):
            order.action_family_pos_full_refund()
        states = {r["id"]: r["state"] for r in member._family_pos_history()["rows"]}
        self.assertEqual(states[order.id], "partially_refunded")
        second = order.action_family_pos_partial_refund("partial-refund-0002", items)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(grant._used(), 0)
        self.assertEqual(len(order.family_pos_refund_ids), 2)
        with self.assertRaises(ValidationError):
            order.action_family_pos_partial_refund("partial-refund-0003", items)
        states = {r["id"]: r["state"] for r in member._family_pos_history()["rows"]}
        self.assertEqual(states[order.id], "refunded")

    def test_session_close_and_refund_in_next_session(self):
        owner, buyer, grant, order = self._fixture()
        info = order.action_family_pos_prepare(grant.id)
        member = self.env["pos.order"].with_user(buyer)
        preview = member._family_pos_consent(order.id, info["code"])
        member._family_pos_consent(order.id, info["code"], preview["digest"])
        order.action_family_pos_finalize()
        invoice = order.account_move
        total = order.amount_total
        session = order.session_id
        config = order.config_id
        self.assertTrue(session.close_session_from_ui()["status"])
        self.assertEqual(session.state, "closed")
        self.assertEqual(order.state, "done")
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(grant._used(), total)
        config.open_ui()
        next_session = config.current_session_id
        self.assertNotEqual(next_session, session)
        next_session.set_opening_control(0, "")
        result = order.action_family_pos_full_refund()
        refund = self.env["pos.order"].browse(result["id"])
        self.assertEqual(refund.session_id, next_session)
        self.assertEqual(refund.account_move.reversed_entry_id, invoice)
        self.assertEqual(grant._used(), 0)
        self.assertTrue(next_session.close_session_from_ui()["status"])
        self.assertEqual(next_session.state, "closed")
        self.assertEqual(refund.state, "done")
        self.assertEqual(refund.account_move.state, "posted")
        self.assertEqual(order.action_family_pos_full_refund(), result)

    def test_competing_approved_orders_cannot_exceed_cap(self):
        owner, buyer, grant, first = self._fixture()
        second, _ = self.create_backend_pos_order({
            "pos_config": first.config_id,
            "order_data": {"partner_id": owner.partner_id.id},
            "line_data": [{"product_id": first.lines.product_id.id, "qty": 4}]})
        member = self.env["pos.order"].with_user(buyer)
        for order in first | second:
            info = order.action_family_pos_prepare(grant.id)
            preview = member._family_pos_consent(order.id, info["code"])
            member._family_pos_consent(order.id, info["code"], preview["digest"])
        self.assertEqual(grant._used(), 0)
        first.action_family_pos_finalize()
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            second.action_family_pos_finalize()
        self.assertEqual(second.state, "draft")
        self.assertFalse(second.payment_ids)
        self.assertFalse(second.account_move)
        self.assertEqual(grant._used(), first.amount_total)
        first.action_family_pos_full_refund()
        second.action_family_pos_finalize()
        self.assertEqual(grant._used(), second.amount_total)
        self.assertEqual(second.account_move.state, "posted")

    def test_pending_checkout_blocks_session_close_until_cancelled(self):
        owner, buyer, grant, order = self._fixture()
        order.action_family_pos_prepare(grant.id)
        session = order.session_id
        result = session.close_session_from_ui()
        self.assertFalse(result["status"])
        self.assertEqual(result["type"], "draft_orders")
        self.assertEqual(session.state, "opened")
        order.action_family_pos_abort()
        self.assertEqual(grant._used(), 0)
        self.assertTrue(session.close_session_from_ui()["status"])
        self.assertEqual(session.state, "closed")
