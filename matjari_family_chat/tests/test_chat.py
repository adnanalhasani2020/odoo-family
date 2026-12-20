from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestFamilyChat(TransactionCase):
    def setUp(self):
        super().setUp()
        group = self.env.ref("base.group_portal")
        users = self.env["res.users"]
        self.owner, self.member, self.other = users.create([
            {"name": name, "login": login, "group_ids": [Command.set([group.id])]}
            for name, login in [("Owner", "family-chat-owner"), ("Member", "family-chat-member"),
                                ("Other", "family-chat-other")]
        ])
        identity = self.env["matjari.phone.identity"].sudo()
        for user, phone in zip((self.owner, self.member, self.other),
                              ("+967700000191", "+967700000192", "+967700000193")):
            identity._bind(user, phone, "sms")
        self.family = self.env["matjari.family"].with_user(self.owner)
        self.fid = self.family._create_family("Chat family")
        self.mid = self.family._invite(self.fid, "+967700000192")
        self.chat = self.env["matjari.family.member"]

    def test_consent_and_revocation(self):
        owner = self.chat.with_user(self.owner)
        member = self.chat.with_user(self.member)
        self.assertFalse(owner._chat_directory()["rows"])
        with self.assertRaises(AccessError):
            member._chat_messages(self.mid)
        self.family.with_user(self.member)._respond(self.mid, True)
        first = owner._chat_send(self.mid, "hello", "a" * 32)
        self.assertEqual(first["id"], owner._chat_send(self.mid, "hello", "a" * 32)["id"])
        with self.assertRaises(ValidationError):
            owner._chat_send(self.mid, "changed", "a" * 32)
        self.assertFalse(member._chat_messages(self.mid)["rows"][0]["mine"])
        with self.assertRaises(AccessError):
            self.chat.with_user(self.other)._chat_messages(self.mid)
        self.family._set_member_suspended(self.mid, True)
        with self.assertRaises(AccessError):
            member._chat_send(self.mid, "blocked", "b" * 32)
        self.assertFalse(owner._chat_directory()["rows"])
