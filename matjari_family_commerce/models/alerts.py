"""Bounded native-mail alerts; never authorize or modify a purchase."""
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.tools import float_compare


class FamilyGrant(models.Model):
    _inherit = "matjari.family.grant"

    alert_checked_at = fields.Datetime(readonly=True, copy=False, index=True)
    alert_expiring_end = fields.Datetime(readonly=True, copy=False)
    alert_expired_end = fields.Datetime(readonly=True, copy=False)
    alert_low_cap = fields.Boolean(readonly=True, copy=False)

    def _check_family_alerts(self, now):
        """Call under the same family/scope locks as checkout."""
        self.ensure_one()
        grant = self.sudo()
        family = grant.member_id.family_id
        family._lock()
        grant.member_id.invalidate_recordset()
        grant.invalidate_recordset()
        grant.scope_id._lock()
        vals = {"alert_checked_at": now}
        member = grant.member_id
        if (grant.revoked or family.archived or member.state != "active"
                or not grant.scope_id.approved or not family.owner_id.active
                or not member.user_id.active):
            grant.write(vals)
            return
        users = family.owner_id | member.user_id
        identities = self.env["matjari.phone.identity"].sudo()
        if identities.search_count([("user_id", "in", users.ids)]) != len(users):
            grant.write(vals)
            return
        if now >= grant.ends_at:
            if now - grant.ends_at <= timedelta(days=7) and grant.alert_expired_end != grant.ends_at:
                family._notify_users(users, _("A family purchase permission has expired."))
                vals["alert_expired_end"] = grant.ends_at
        else:
            if (grant.ends_at - now <= timedelta(hours=72)
                    and grant.alert_expiring_end != grant.ends_at):
                family._notify_users(users, _("A family purchase permission expires within three days."))
                vals["alert_expiring_end"] = grant.ends_at
            if grant.starts_at <= now and grant.currency_id == grant.company_id.currency_id:
                used = grant._used()
                low = float_compare(used, grant.limit_amount * 0.8,
                                    precision_rounding=grant.currency_id.rounding) >= 0
                if low and not grant.alert_low_cap:
                    family._notify_users(users, _("A family purchase permission has used at least 80% of its total spending limit."))
                vals["alert_low_cap"] = low
        grant.write(vals)

    @api.model
    def _cron_family_alerts(self):
        """Scan at most 100 grants per invocation, oldest checks first."""
        now = fields.Datetime.now()
        grants = self.sudo()
        domain = [("revoked", "=", False), ("member_id.state", "=", "active"),
                  ("member_id.family_id.archived", "=", False),
                  ("scope_id.approved", "=", True),
                  ("ends_at", ">=", now - timedelta(days=7))]
        unseen = grants.search(domain + [("alert_checked_at", "=", False)], order="id", limit=100)
        seen = grants.search(domain + [("alert_checked_at", "!=", False)],
                             order="alert_checked_at asc, id asc", limit=100 - len(unseen)) if len(unseen) < 100 else grants.browse()
        for grant in unseen | seen:
            grant._check_family_alerts(now)
            # Native scheduler can stop before exceeding its time budget.
            if not self.env["ir.cron"]._commit_progress(1):
                break
