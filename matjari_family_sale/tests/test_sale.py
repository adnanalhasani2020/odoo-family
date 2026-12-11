from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestFamilySale(TransactionCase):
    def test_quote_and_confirm(self):
        users = self.env["res.users"]
        sponsor = users.create({"name": "Sale sponsor", "login": "family-sale-sponsor"})
        buyer = users.create({"name": "Sale buyer", "login": "family-sale-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(sponsor, "+967700000021", "sms")
        identity._bind(buyer, "+967700000022", "sms")
        service = self.env["matjari.family"]
        family = service.with_user(sponsor)._create_family("Sale family")
        member = service.with_user(sponsor)._invite(family, "+967700000022")
        service.with_user(buyer)._respond(member, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": sponsor.id, "approved": True})
        product = self.env["product.product"].create({"name": "Family service",
            "type": "service", "list_price": 10, "taxes_id": [(5, 0, 0)]})
        now = fields.Datetime.now()
        gid = self.env["matjari.family.grant"].with_user(sponsor)._configure(
            member, scope.id, str(now - timedelta(hours=1)), str(now + timedelta(days=1)),
            1000, "allow", product.ids)
        orders = self.env["sale.order"].with_user(buyer)
        key = "family-checkout-0001"
        lines = [{"product_id": product.id, "quantity": 2}]
        with self.assertRaises(ValidationError):
            orders._family_quote(gid, key, [{"product_id": product.id, "quantity": 2, "price_unit": 0}])
        first = orders._family_quote(gid, key, lines)
        self.assertEqual(first["id"], orders._family_quote(gid, key, lines)["id"])
        order = self.env["sale.order"].browse(first["id"])
        self.assertEqual(order.partner_id, sponsor.partner_id)
        self.assertEqual(order.family_buyer_id, buyer)
        self.assertEqual(order.state, "draft")
        with self.assertRaises(AccessError):
            order.write({"family_grant_id": False})
        with self.assertRaises(AccessError):
            order.write({"state": "sale"})
        with self.assertRaises(UserError):
            order.order_line.write({"price_unit": 1})
        order.action_confirm()
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.family_grant_id._used(), order.amount_total)
        with self.assertRaises(UserError):
            order.write({"state": "cancel"})

        # Native cancellation of an uninvoiced, undelivered service order
        # releases the commitment while preserving the original spend amount.
        if order.locked:
            order.write({"locked": False})
        order.action_cancel()
        self.assertEqual(order.state, "cancel")
        self.assertEqual(order.family_grant_id._used(), 0)
        spend = self.env["matjari.family.spend"].search([
            ("grant_id", "=", gid), ("reference", "=", order._family_reference())])
        self.assertEqual(spend.state, "released")
        self.assertEqual(spend.amount, order.amount_total)
        self.assertTrue(spend.released_at)
        with self.assertRaises(UserError):
            order.write({"state": "draft"})
