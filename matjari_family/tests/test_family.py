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

    def test_activity_is_scoped_and_paginated(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Audit owner", "login": "family-audit-owner"})
        member = users.create({"name": "Audit member", "login": "family-audit-member"})
        other = users.create({"name": "Audit other", "login": "family-audit-other"})
        stranger = users.create({"name": "Audit stranger", "login": "family-audit-stranger"})
        identity = self.env["matjari.phone.identity"].sudo()
        for i, user in enumerate((owner, member, other, stranger), 1):
            identity._bind(user, "+96770000009%s" % i, "sms")
        service = self.env["matjari.family"]
        fid = service.with_user(owner)._create_family("Activity")
        mid = service.with_user(owner)._invite(fid, "+967700000092")
        service.with_user(member)._respond(mid, True)
        service.with_user(owner)._invite(fid, "+967700000093")
        service.with_user(owner)._remove(mid)
        rows = service.with_user(member)._activity(fid)["rows"]
        self.assertEqual([r["event"] for r in rows], ["remove", "accept", "invite"])
        self.assertTrue(all(r["membership_id"] == mid for r in rows))
        with self.assertRaises(AccessError):
            service.with_user(stranger)._activity(fid)
        with self.assertRaises(ValidationError):
            service.with_user(owner)._activity(fid, True)
        for i in range(51):
            service.with_user(owner)._rename_family(fid, "Activity %s" % i)
        page = service.with_user(owner)._activity(fid)
        self.assertEqual(len(page["rows"]), 50)
        self.assertTrue(page["next_before_id"])
        next_page = service.with_user(owner)._activity(fid, page["next_before_id"])
        self.assertTrue(next_page["rows"])
        self.assertLess(next_page["rows"][0]["id"], page["rows"][-1]["id"])

    def test_invitation_quota_counts_failed_and_duplicate_requests(self):
        from datetime import timedelta

        users = self.env["res.users"]
        owner = users.create({"name": "Quota owner", "login": "family-quota-owner"})
        member = users.create({"name": "Quota member", "login": "family-quota-member"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000097", "sms")
        identity._bind(member, "+967700000098", "sms")
        service = self.env["matjari.family"].with_user(owner)
        first = service._create_family("First")
        second = service._create_family("Second")
        for _ in range(8):
            self.assertEqual(service._invite_request(first, "invalid")["error"], "invite_unavailable")
        invite = service._invite_request(first, "+967700000098")
        self.assertTrue(invite["id"])
        self.assertEqual(service._invite_request(first, "+967700000098"), invite)
        self.assertEqual(service._invite_request(second, "+967700000098")["error"], "invite_rate_limited")
        quota = self.env["matjari.family.invite.guard"].sudo()
        now = self.env.cr.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        for h in range(3):
            for _ in range(10):
                self.assertTrue(quota._consume(owner, now + timedelta(hours=h)))
            self.assertFalse(quota._consume(owner, now + timedelta(hours=h)))
        self.assertFalse(quota._consume(owner, now + timedelta(hours=4)))
        self.assertTrue(quota._consume(owner, now + timedelta(days=1)))
        self.assertTrue(quota._consume(member, now + timedelta(days=1)))
