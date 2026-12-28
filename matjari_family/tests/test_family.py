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

    def test_verified_identity_survives_number_change(self):
        from odoo.addons.matjari_phone_identity.identity import account_number

        users = self.env["res.users"]
        owner = users.create({"name": "Phone owner", "login": "family-phone-owner",
                              "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        member = users.create({"name": "Phone member", "login": "family-phone-member",
                               "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000071", "sms")
        identity._bind(member, "+967700000072", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Phone changes")
        mid = family.with_user(owner)._invite(fid, "+967700000072")
        family.with_user(member)._respond(mid, True)
        partner = member.partner_id
        number = account_number(member)
        identity._bind(member, "+967700000073", "whatsapp")
        self.assertEqual(member.partner_id, partner)
        self.assertEqual(account_number(member), number)
        self.assertEqual(family.with_user(owner)._invite(fid, "+967700000073"), mid)
        with self.assertRaises(ValidationError):
            family.with_user(owner)._invite(fid, "+967700000072")
        self.assertEqual(family.with_user(member)._list_for_actor()["memberships"][0]["id"], mid)
        with self.assertRaises(AccessError):
            family.with_user(member).browse(fid).check_access("read")
        with self.assertRaises(AccessError):
            self.env["matjari.family.member"].with_user(member).browse(mid).check_access("write")

    def test_family_lifecycle(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Lifecycle owner", "login": "family-life-owner"})
        member = users.create({"name": "Lifecycle member", "login": "family-life-member"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000081", "sms")
        identity._bind(member, "+967700000082", "sms")
        service = self.env["matjari.family"]
        fid = service.with_user(owner)._create_family("Lifecycle")
        mid = service.with_user(owner)._invite(fid, "+967700000082")
        service.with_user(member)._respond(mid, True)
        with self.assertRaises(AccessError):
            service.with_user(member)._set_member_suspended(mid, True)
        service.with_user(owner)._rename_family(fid, "Renamed")
        service.with_user(owner)._set_member_suspended(mid, True)
        row = self.env["matjari.family.member"].browse(mid)
        self.assertEqual(row.state, "suspended")
        self.assertEqual(service.with_user(owner)._invite(fid, "+967700000082"), mid)
        self.assertEqual(row.state, "suspended")
        service.with_user(owner)._set_member_suspended(mid, False)
        self.assertEqual(row.state, "active")
        service.with_user(owner)._archive_family(fid)
        self.assertEqual(row.state, "removed")
        self.assertTrue(service.browse(fid).archived)
        with self.assertRaises(ValidationError):
            service.with_user(owner)._invite(fid, "+967700000082")

    def test_one_owner_can_manage_multiple_independent_families(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Multiple families owner", "login": "family-multi-owner"})
        member = users.create({"name": "Multiple families member", "login": "family-multi-member"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000091", "sms")
        identity._bind(member, "+967700000092", "sms")
        service = self.env["matjari.family"]
        first = service.with_user(owner)._create_family("First family")
        second = service.with_user(owner)._create_family("Second family")
        self.assertNotEqual(first, second)
        self.assertEqual({row["id"] for row in service.with_user(owner)._list_for_actor()["owned"]},
                         {first, second})
        first_membership = service.with_user(owner)._invite(first, "+967700000092")
        second_membership = service.with_user(owner)._invite(second, "+967700000092")
        self.assertNotEqual(first_membership, second_membership)
        service.with_user(member)._respond(first_membership, True)
        service.with_user(member)._respond(second_membership, True)
        service.with_user(owner)._archive_family(first)
        self.assertEqual(service.browse(first).member_ids.state, "removed")
        self.assertEqual(service.browse(second).member_ids.state, "active")
        self.assertFalse(service.browse(second).archived)
        with self.assertRaises(AccessError):
            service.with_user(member)._rename_family(second, "Unauthorized")
