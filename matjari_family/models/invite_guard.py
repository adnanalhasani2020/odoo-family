"""Family-specific invitation quotas, independent of OTP verification."""
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class InvitationGuard(models.Model):
    _name = "matjari.family.invite.guard"
    _description = "Family invitation quota"
    _rec_name = "user_id"

    user_id = fields.Many2one("res.users", required=True, ondelete="cascade", index=True)
    hour_start = fields.Datetime(required=True)
    day_start = fields.Datetime(required=True)
    hour_count = fields.Integer(required=True, default=0)
    day_count = fields.Integer(required=True, default=0)
    _unique_user = models.Constraint("UNIQUE(user_id)", "Only one invitation quota per account.")

    @api.model
    def _consume(self, actor, now):
        """Atomic UTC fixed windows; no phone numbers or lookup results stored.

        Concurrent first requests contend on the unique user key. PostgreSQL
        serialization failures propagate for Odoo's normal transaction retry.
        """
        hour = now.replace(minute=0, second=0, microsecond=0)
        day = hour.replace(hour=0)
        self.env.cr.execute("""
            INSERT INTO matjari_family_invite_guard AS q
                (user_id, hour_start, day_start, hour_count, day_count,
                 create_uid, create_date, write_uid, write_date)
            VALUES (%s, %s, %s, 1, 1, %s, %s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE SET
                hour_count = CASE WHEN q.hour_start = EXCLUDED.hour_start
                    THEN q.hour_count + 1 ELSE 1 END,
                day_count = CASE WHEN q.day_start = EXCLUDED.day_start
                    THEN q.day_count + 1 ELSE 1 END,
                hour_start = EXCLUDED.hour_start,
                day_start = EXCLUDED.day_start,
                write_uid = EXCLUDED.write_uid, write_date = EXCLUDED.write_date
            WHERE (q.hour_start <> EXCLUDED.hour_start OR q.hour_count < 10)
              AND (q.day_start <> EXCLUDED.day_start OR q.day_count < 30)
            RETURNING id
        """, (actor.id, hour, day, actor.id, now, actor.id, now))
        allowed = bool(self.env.cr.fetchone())
        self.invalidate_model()
        return allowed


class Family(models.Model):
    _inherit = "matjari.family"

    @api.model
    def _invite_request(self, family_id, phone):
        """Public-route adapter. Return expected failures to preserve the quota.

        Only expected validation failures are handled; database and unexpected
        access errors roll back and propagate through the usual Odoo machinery.
        """
        actor = self._actor()
        self._owned(family_id)
        if not self.env["matjari.family.invite.guard"].sudo()._consume(actor, self.env.cr.now()):
            return {"id": None, "error": "invite_rate_limited",
                    "message": _("Too many invitations. Try again later.")}
        try:
            with self.env.cr.savepoint():
                member_id = self._invite(family_id, phone)
        except ValidationError:
            return {"id": None, "error": "invite_unavailable",
                    "message": _("Invitation unavailable. Check the number or try again later.")}
        return {"id": member_id}
