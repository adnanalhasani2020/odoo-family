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
        history = orders.with_user(sponsor)._family_order_history(family)["orders"]
        self.assertEqual([row["id"] for row in history], [order.id])
        self.assertEqual(history[0]["membership_id"], member)
        self.assertEqual(orders._family_order_history(family)["orders"][0]["id"], order.id)
        outsider = users.create({"name": "Unrelated buyer", "login": "sale-history-outsider"})
        identity._bind(outsider, "+967700000193", "sms")
        with self.assertRaises(AccessError):
            orders.with_user(outsider)._family_order_history(family)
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

    def test_native_merchant_discovery(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Merchant owner", "login": "merchant-owner"})
        other = users.create({"name": "Other owner", "login": "merchant-other"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000051", "sms")
        identity._bind(other, "+967700000052", "sms")
        families = self.env["matjari.family"]
        fid = families.with_user(owner)._create_family("Merchant discovery")
        other_id = families.with_user(other)._create_family("Other family")
        scopes = self.env["matjari.family.merchant.scope"]
        company = self.env.company
        owner_service = scopes.with_user(owner)
        with self.assertRaises(AccessError):
            scopes.with_user(other)._family_merchant_accounts(fid)
        with self.assertRaises(AccessError):
            owner_service._family_request_merchant(fid, company.id)
        product = self.env["product.product"].create({
            "name": "Native service", "type": "service", "list_price": 10})
        order = self.env["sale.order"].create({"partner_id": owner.partner_id.id,
            "company_id": company.id, "order_line": [(0, 0, {
                "product_id": product.id, "product_uom_qty": 1})]})
        self.assertFalse(owner_service._family_merchant_accounts(fid)["rows"])
        order.action_confirm()
        order.flush_recordset(["state", "partner_id", "company_id"])
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.partner_id, owner.partner_id)
        self.assertIn(order, self.env["sale.order"].with_user(owner).sudo().with_context({}).search([("partner_id", "=", owner.partner_id.id), ("state", "=", "sale")]))
        self.assertIn(company.id, owner_service._family_merchant_evidence(owner))
        result = owner_service._family_merchant_accounts(fid)["rows"]
        self.assertEqual([row["company_id"] for row in result], [company.id])
        self.assertFalse(result[0]["approved"])
        self.assertFalse(scopes.with_user(other)._family_merchant_accounts(other_id)["rows"])
        requested = owner_service._family_request_merchant(fid, company.id)
        self.assertFalse(requested["approved"])
        self.assertEqual(requested, owner_service._family_request_merchant(fid, company.id))
        self.assertFalse(self.env["matjari.family.grant"].with_user(owner)._scopes(fid))
        scopes.browse(requested["scope_id"]).write({"approved": True})
        self.assertTrue(owner_service._family_merchant_accounts(fid)["rows"][0]["approved"])
        self.assertEqual(self.env["matjari.family.grant"].with_user(owner)._scopes(fid)[0]["id"],
                         requested["scope_id"])
