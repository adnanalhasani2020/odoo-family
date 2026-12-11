from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.matjari_phone_identity.phone import canonical_phone


class Family(models.Model):
    _name = "matjari.family"
    _description = "Family"
    _order = "id desc"

    name = fields.Char(required=True)
    owner_id = fields.Many2one("res.users", required=True, ondelete="restrict", index=True)
    archived = fields.Boolean(default=False, readonly=True, copy=False)
    member_ids = fields.One2many("matjari.family.member", "family_id")
    lock_version = fields.Integer(default=0, readonly=True, copy=False)

    @api.model
    def _actor(self):
        actor = self.env.user
        if not actor.active or actor._is_public() or not self.env["matjari.phone.identity"].sudo().search_count([("user_id", "=", actor.id)]):
            raise AccessError(_("Verified platform account required."))
        return actor

    @api.model
    def _owned(self, family_id):
        actor = self._actor()
        family = self.sudo().search([("id", "=", family_id), ("owner_id", "=", actor.id)], limit=1)
        if not family:
            raise AccessError(_("Family not available."))
        return family

    def _lock(self):
        self.ensure_one()
        # Updating the row forces stale repeatable-read transactions to retry.
        self.env.cr.execute(
            "UPDATE matjari_family SET lock_version = COALESCE(lock_version, 0) + 1 WHERE id = %s",
            [self.id],
        )
        self.invalidate_recordset()

    def _audit(self, actor, event, member=None):
        self.ensure_one()
        self.env["matjari.family.audit"].sudo().create({
            "family_id": self.id, "actor_id": actor.id, "event": event,
            "member_id": member.id if member else False,
        })

    @api.model
    def _notify_users(self, recipients, message):
        """Reuse native mail; no monetary information in notification text."""
        recipients = recipients.sudo().filtered("active")
        partners = recipients.partner_id
        if partners:
            self.env["mail.thread"].sudo().with_context(mail_notify_force_send=False).message_notify(
                partner_ids=partners.ids, subject=_("Family activity"), body=message)

    @api.model
    def _create_family(self, name):
        actor = self._actor()
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise ValidationError(_("Enter a family name."))
        family = self.sudo().create({"name": name.strip(), "owner_id": actor.id})
        family._audit(actor, "create")
        return family.id

    @api.model
    def _invite(self, family_id, phone):
        actor = self._actor()
        family = self._owned(family_id)
        family._lock()
        if family.archived:
            raise ValidationError(_("Archived family."))
        try:
            number = canonical_phone(phone)
        except ValueError:
            raise ValidationError(_("Enter an international phone number."))
        identity = self.env["matjari.phone.identity"].sudo().search([
            ("number", "=", number), ("user_id.active", "=", True)], limit=1)
        if not identity or identity.user_id.id == actor.id:
            raise ValidationError(_("No eligible registered account."))
        members = self.env["matjari.family.member"].sudo()
        member = members.search([("family_id", "=", family.id), ("user_id", "=", identity.user_id.id)], limit=1)
        if member and member.state in ("pending", "active", "suspended"):
            return member.id
        if members.search_count([("family_id", "=", family.id), ("state", "in", ["pending", "active", "suspended"])]) >= 50:
            raise ValidationError(_("Family member limit reached."))
        if member:
            member.write({"state": "pending"})
        else:
            member = members.create({"family_id": family.id, "user_id": identity.user_id.id})
        family._audit(actor, "invite", member)
        family._notify_users(member.user_id, _("You have a family invitation."))
        return member.id

    @api.model
    def _respond(self, membership_id, accept):
        actor = self._actor()
        if type(accept) is not bool:
            raise ValidationError(_("Expected a boolean response."))
        member = self.env["matjari.family.member"].sudo().search([
            ("id", "=", membership_id), ("user_id", "=", actor.id)], limit=1)
        if not member:
            raise AccessError(_("Invitation not available."))
        family = member.family_id
        family._lock()
        member.invalidate_recordset()
        if family.archived or member.state != "pending":
            raise ValidationError(_("Invitation is no longer pending."))
        member.write({"state": "active" if accept else "declined"})
        family._audit(actor, "accept" if accept else "decline", member)
        family._notify_users(family.owner_id, _("A member has responded to your family invitation."))
        return True

    @api.model
    def _remove(self, membership_id):
        actor = self._actor()
        member = self.env["matjari.family.member"].sudo().browse(membership_id).exists()
        if not member or actor.id not in (member.user_id.id, member.family_id.owner_id.id):
            raise AccessError(_("Membership not available."))
        family = member.family_id
        family._lock()
        member.invalidate_recordset()
        if member.state in ("pending", "active", "suspended"):
            member._before_family_removal()
            member.write({"state": "removed"})
            family._audit(actor, "remove", member)
            family._notify_users((family.owner_id | member.user_id) - actor, _("A family membership has been removed."))
        return True

    @api.model
    def _rename_family(self, family_id, name):
        actor = self._actor()
        family = self._owned(family_id)
        family._lock()
        if family.archived or not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise ValidationError(_("Invalid family name or archived family."))
        family.write({"name": name.strip()})
        family._audit(actor, "rename")
        return True

    @api.model
    def _set_member_suspended(self, membership_id, suspended):
        actor = self._actor()
        if type(suspended) is not bool:
            raise ValidationError(_("Expected a boolean."))
        member = self.env["matjari.family.member"].sudo().search([
            ("id", "=", membership_id), ("family_id.owner_id", "=", actor.id)], limit=1)
        if not member:
            raise AccessError(_("Membership not available."))
        family = member.family_id
        family._lock()
        member.invalidate_recordset()
        if family.archived or member.state not in ("active", "suspended"):
            raise ValidationError(_("Active or suspended member required."))
        target = "suspended" if suspended else "active"
        if member.state != target:
            if suspended:
                member._before_family_removal()
            member.write({"state": target})
            family._audit(actor, "suspend" if suspended else "resume", member)
            family._notify_users(member.user_id, _("Your family membership status has changed."))
        return True

    @api.model
    def _archive_family(self, family_id):
        actor = self._actor()
        family = self._owned(family_id)
        family._lock()
        if not family.archived:
            members = family.member_ids.filtered(lambda m: m.state in ("pending", "active", "suspended"))
            members._before_family_removal()
            members.write({"state": "removed"})
            family.write({"archived": True})
            family._audit(actor, "archive")
            family._notify_users(members.user_id, _("A family you joined has been archived."))
        return True

    @api.model
    def _set_relationship(self, membership_id, relationship):
        actor = self._actor()
        if relationship not in ("unspecified", "spouse", "child", "parent", "sibling", "relative", "other"):
            raise ValidationError(_("Invalid relationship."))
        member = self.env["matjari.family.member"].sudo().search([
            ("id", "=", membership_id), ("family_id.owner_id", "=", actor.id)], limit=1)
        if not member:
            raise AccessError(_("Membership unavailable."))
        family = member.family_id
        family._lock()
        member.invalidate_recordset()
        if family.archived or member.state not in ("pending", "active", "suspended"):
            raise ValidationError(_("Current membership required."))
        if member.relationship != relationship:
            member.write({"relationship": relationship})
            family._audit(actor, "relationship", member)
        return True

    @api.model
    def _activity(self, family_id, before_id=None):
        """Owner sees all lifecycle events; members see only their own."""
        actor = self._actor()
        if before_id is not None and (type(before_id) is not int or not 0 < before_id <= 2147483647):
            raise ValidationError(_("Invalid activity cursor."))
        family = self.sudo().browse(family_id).exists()
        if not family:
            raise AccessError(_("Family not available."))
        domain = [("family_id", "=", family.id)]
        if family.owner_id != actor:
            member = self.env["matjari.family.member"].sudo().search([
                ("family_id", "=", family.id), ("user_id", "=", actor.id)], limit=1)
            if not member:
                raise AccessError(_("Family not available."))
            domain.append(("member_id", "=", member.id))
        if before_id is not None:
            domain.append(("id", "<", before_id))
        rows = self.env["matjari.family.audit"].sudo().search(domain, limit=51, order="id desc")
        return {"rows": [{"id": row.id, "event": row.event,
                          "membership_id": row.member_id.id or None,
                          "created_at": str(row.create_date),
                          "actor": row.actor_id.name}
                         for row in rows[:50]],
                "next_before_id": rows[49].id if len(rows) > 50 else None}

    @api.model
    def _list_for_actor(self):
        actor = self._actor()
        families = self.sudo().search([("owner_id", "=", actor.id)])
        memberships = self.env["matjari.family.member"].sudo().search([
            ("user_id", "=", actor.id), ("state", "in", ["pending", "active", "suspended"])])
        return {
            "owned": [{"id": f.id, "name": f.name, "archived": f.archived, "members": [
                {"id": m.id, "name": m.user_id.name, "state": m.state, "relationship": m.relationship}
                for m in f.member_ids]} for f in families],
            "memberships": [{"id": m.id, "family_id": m.family_id.id,
                "family": m.family_id.name, "owner": m.family_id.owner_id.name,
                "state": m.state} for m in memberships],
        }


class Member(models.Model):
    _name = "matjari.family.member"
    _description = "Family membership"

    family_id = fields.Many2one("matjari.family", required=True, ondelete="restrict", index=True)
    user_id = fields.Many2one("res.users", required=True, ondelete="restrict", index=True)
    relationship = fields.Selection([("unspecified", "Unspecified"), ("spouse", "Spouse"),
        ("child", "Child"), ("parent", "Parent"), ("sibling", "Sibling"),
        ("relative", "Relative"), ("other", "Other")], default="unspecified", required=True)
    state = fields.Selection([("pending", "Pending"), ("active", "Active"),
        ("declined", "Declined"), ("removed", "Removed"), ("suspended", "Suspended")], default="pending", required=True)
    _unique_member = models.Constraint("UNIQUE(family_id, user_id)", "Membership already exists.")

    def _before_family_removal(self):
        """Extension point for revoking dependent permissions."""
        return None


class Audit(models.Model):
    _name = "matjari.family.audit"
    _description = "Family audit"
    _order = "id desc"

    family_id = fields.Many2one("matjari.family", required=True, ondelete="restrict", index=True)
    actor_id = fields.Many2one("res.users", required=True, ondelete="restrict")
    member_id = fields.Many2one("matjari.family.member", ondelete="restrict")
    event = fields.Selection([("create", "Create"), ("invite", "Invite"),
        ("accept", "Accept"), ("decline", "Decline"), ("remove", "Remove"),
        ("rename", "Rename"), ("suspend", "Suspend"), ("resume", "Resume"), ("archive", "Archive"), ("relationship", "Relationship")], required=True)
