import hashlib
import re

from markupsafe import Markup, escape
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class FamilyMemberChat(models.Model):
    _name = "matjari.family.member"
    _inherit = ["matjari.family.member", "mail.thread"]

    @api.model
    def _chat_actor(self):
        return self.env["matjari.family"].with_context({})._actor()

    @api.model
    def _chat_scope(self, membership_id, lock=False):
        actor = self._chat_actor()
        if type(membership_id) is not int or not 0 < membership_id <= 2147483647:
            raise ValidationError(_("Invalid membership."))
        member = self.sudo().with_context({}).search([
            ("id", "=", membership_id),
            "|", ("user_id", "=", actor.id), ("family_id.owner_id", "=", actor.id),
        ], limit=1)
        if not member:
            raise AccessError(_("Conversation unavailable."))
        family = member.family_id
        if lock:
            family._lock()
            member.invalidate_recordset()
        participants = member.user_id | family.owner_id
        verified = self.env["matjari.phone.identity"].sudo().with_context({}).search_count([
            ("user_id", "in", participants.ids),
        ])
        if (family.archived or member.state != "active" or len(participants) != 2
                or any(not u.active or u._is_public() for u in participants)
                or verified != 2 or actor.id not in participants.ids):
            raise AccessError(_("Conversation unavailable."))
        return member

    @api.model
    def _chat_directory(self, before_id=None):
        actor = self._chat_actor()
        domain = [
            ("state", "=", "active"), ("family_id.archived", "=", False),
            "|", ("user_id", "=", actor.id), ("family_id.owner_id", "=", actor.id),
        ]
        if before_id is not None:
            if type(before_id) is not int or not 0 < before_id <= 2147483647:
                raise ValidationError(_("Invalid cursor."))
            domain.append(("id", "<", before_id))
        members = self.sudo().with_context({}).search(domain, order="id desc", limit=51)
        rows = []
        for member in members[:50]:
            try:
                self._chat_scope(member.id)
            except AccessError:
                continue
            peer = member.family_id.owner_id if member.user_id.id == actor.id else member.user_id
            rows.append({"id": member.id, "family_id": member.family_id.id,
                         "family": member.family_id.name, "name": peer.name})
        return {"rows": rows, "next_before_id": members[49].id if len(members) > 50 else None}

    @api.model
    def _chat_domain(self, member):
        return [("model", "=", self._name), ("res_id", "=", member.id),
                ("message_type", "=", "comment"),
                ("subtype_id", "=", self.env.ref("matjari_family_chat.mt_family_chat").id)]

    @api.model
    def _chat_row(self, member, message):
        return {"id": message.id, "body": str(message.body or ""),
                "date": fields.Datetime.to_string(message.date),
                "mine": message.author_id.id == self.env.user.partner_id.id,
                "author": member.user_id.name if message.author_id == member.user_id.partner_id
                else member.family_id.owner_id.name}

    @api.model
    def _chat_messages(self, membership_id, before_id=None):
        member = self._chat_scope(membership_id)
        domain = self._chat_domain(member)
        if before_id is not None:
            if type(before_id) is not int or not 0 < before_id <= 2147483647:
                raise ValidationError(_("Invalid cursor."))
            domain.append(("id", "<", before_id))
        messages = self.env["mail.message"].sudo().with_context({}).search(domain, order="id desc", limit=51)
        return {"rows": [self._chat_row(member, m) for m in messages[:50]],
                "next_before_id": messages[49].id if len(messages) > 50 else None}

    @api.model
    def _chat_send(self, membership_id, text, request_key):
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValidationError(_("Invalid message."))
        if not isinstance(request_key, str) or not re.fullmatch(r"[a-f0-9]{32}", request_key):
            raise ValidationError(_("Invalid request key."))
        member = self._chat_scope(membership_id, lock=True)
        author = self.env.user.partner_id
        digest = hashlib.sha256(f"{member.id}:{self.env.uid}:{request_key}".encode()).hexdigest()
        prefix = f"<matjari-family-{digest}-"
        content_hash = hashlib.sha256(text.strip().encode()).hexdigest()
        message_id = f"{prefix}{content_hash}@matjari.invalid>"
        existing = self.env["mail.message"].sudo().with_context({}).search(
            self._chat_domain(member) + [("message_id", "=like", prefix + "%"),
                                        ("author_id", "=", author.id)], limit=1)
        if existing:
            if existing.message_id != message_id:
                raise ValidationError(_("Request key already used."))
            return self._chat_row(member, existing)
        body = Markup("<p>") + Markup("<br/>").join(escape(text.strip()).splitlines()) + Markup("</p>")
        message = member.with_context(mail_create_nosubscribe=True, mail_post_autofollow=False,
            mail_post_autofollow_author_skip=True).message_post(
            body=body, author_id=author.id, message_type="comment",
            subtype_xmlid="matjari_family_chat.mt_family_chat", message_id=message_id)
        return self._chat_row(member, message)

    def _notify_thread(self, message, **kwargs):
        if message.subtype_id == self.env.ref("matjari_family_chat.mt_family_chat", raise_if_not_found=False):
            return []
        return super()._notify_thread(message, **kwargs)
