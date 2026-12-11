from odoo.tests import TransactionCase, tagged
from odoo.exceptions import AccessError, ValidationError


@tagged("post_install", "-at_install")
class TestFamily(TransactionCase):
    def test_unverified_actor_denied(self):
        user = self.env["res.users"].create({"name": "No phone", "login": "family-no-phone"})
        with self.assertRaises(AccessError):
            self.env["matjari.family"].with_user(user)._create_family("Test")

    def test_invite_consent_and_removal(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Owner", "login": "family-owner"})
        child = users.create({"name": "Member", "login": "family-member"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000001", "sms")
        identity._bind(child, "+967700000002", "sms")
        service = self.env["matjari.family"]
        fid = service.with_user(owner)._create_family("Test family")
        mid = service.with_user(owner)._invite(fid, "+967700000002")
        self.assertEqual(service.with_user(owner)._invite(fid, "+967700000002"), mid)
        with self.assertRaises(AccessError):
            service.with_user(owner)._respond(mid, True)
        service.with_user(child)._respond(mid, True)
        self.assertEqual(self.env["matjari.family.member"].browse(mid).state, "active")
        service.with_user(child)._remove(mid)
        self.assertEqual(self.env["matjari.family.member"].browse(mid).state, "removed")
        with self.assertRaises(ValidationError):
            service.with_user(owner)._invite(fid, "+967700000003")
