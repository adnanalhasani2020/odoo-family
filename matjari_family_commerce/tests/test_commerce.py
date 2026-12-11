from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import AccessError, ValidationError


@tagged("post_install", "-at_install")
class TestCommerce(TransactionCase):
    def test_policy(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Sponsor", "login": "commerce-sponsor"})
        buyer = users.create({"name": "Buyer", "login": "commerce-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000011", "sms")
        identity._bind(buyer, "+967700000012", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Commerce")
        mid = family.with_user(owner)._invite(fid, "+967700000012")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        p = self.env["product.product"].create({"name": "Allowed"})
        blocked = self.env["product.product"].create({"name": "Blocked"})
        now = fields.Datetime.now()
        service = self.env["matjari.family.grant"].with_user(owner)
        gid = service._configure(mid, scope.id, str(now - timedelta(hours=1)),
            str(now + timedelta(days=1)), 100, "allow", p.ids)
        grant = self.env["matjari.family.grant"].browse(gid)
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, blocked, 10, "blocked")
        first = grant._reserve(buyer, self.env.company, p, 60, "order-1")
        self.assertEqual(first, grant._reserve(buyer, self.env.company, p, 60, "order-1"))
        with self.assertRaises(ValidationError):
            grant._reserve(buyer, self.env.company, p, 41, "order-2")
        grant._settle("order-1", False)
        grant._reserve(buyer, self.env.company, p, 100, "order-3")
        grant._settle("order-3", True)
        self.assertEqual(grant._used(), 100)
        family.with_user(owner)._remove(mid)
        self.assertTrue(grant.revoked)
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, p, 1, "order-4")
