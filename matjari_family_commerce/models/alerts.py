"""Bounded native-mail alerts; never authorize or modify a purchase."""
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.tools import float_compare

from ..periods import PERIODS, bounds


def _low_cap(record, cap, period, now):
    if not cap:
        return False
    used = record._used(period, now)
    return used > 0 and float_compare(used, cap * 0.8,
        precision_rounding=record.currency_id.rounding) >= 0


def _period_alerts(record, now):
    """Each calendar period has its own deduplication marker."""
    previous = record.alert_periods or {}
    current = {}
    newly_low = []
    for period, field in PERIODS.items():
        if _low_cap(record, record[field], period, now):
            marker = str(bounds(period, now)[0])
            current[period] = marker
            if previous.get(period) != marker:
                newly_low.append(period)
    return current, newly_low


def _scan_records(records, domain, limit=100):
    unseen = records.search(domain + [("alert_checked_at", "=", False)], order="id", limit=limit)
    seen = records.search(domain + [("alert_checked_at", "!=", False)],
        order="alert_checked_at asc, id asc", limit=limit-len(unseen)) if len(unseen) < limit else records.browse()
    return unseen | seen


class FamilyGrant(models.Model):
    _inherit = "matjari.family.grant"

    alert_checked_at = fields.Datetime(readonly=True, copy=False, index=True)
    alert_expiring_end = fields.Datetime(readonly=True, copy=False)
    alert_expired_end = fields.Datetime(readonly=True, copy=False)
    alert_low_cap = fields.Boolean(readonly=True, copy=False)
    alert_periods = fields.Json(default=dict, readonly=True, copy=False)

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
                low = _low_cap(grant, grant.limit_amount, None, now)
                if low and not grant.alert_low_cap:
                    family._notify_users(users, _("A family purchase permission has used at least 80% of its total spending limit."))
                vals["alert_low_cap"] = low
                markers, newly_low = _period_alerts(grant, now)
                vals["alert_periods"] = markers
                if newly_low:
                    family._notify_users(users, _("A family purchase permission is approaching a periodic spending limit."))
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
        for grant in _scan_records(grants, domain):
            grant._check_family_alerts(now)
            # Native scheduler can stop before exceeding its time budget.
            if not self.env["ir.cron"]._commit_progress(1):
                break


class FamilyBudget(models.Model):
    _inherit = "matjari.family.budget"

    alert_checked_at = fields.Datetime(readonly=True, copy=False, index=True)
    alert_low_cap = fields.Boolean(readonly=True, copy=False)
    alert_periods = fields.Json(default=dict, readonly=True, copy=False)

    def _check_budget_alerts(self, now):
        self.ensure_one()
        budget = self.sudo()
        family = budget.family_id
        family._lock()
        budget.invalidate_recordset()
        budget.scope_id._lock()
        vals = {"alert_checked_at": now}
        owner = family.owner_id
        if (not budget.enabled or family.archived or not budget.scope_id.approved
                or not owner.active or budget.currency_id != budget.company_id.currency_id
                or not self.env["matjari.phone.identity"].sudo().search_count([("user_id", "=", owner.id)])):
            budget.write(vals)
            return
        # Historical commitments in a different currency are not comparable.
        if self.env["matjari.family.spend"].sudo().search_count([
                ("grant_id.member_id.family_id", "=", family.id),
                ("grant_id.scope_id", "=", budget.scope_id.id),
                ("state", "in", ["reserved", "posted"]),
                ("currency_id", "!=", budget.currency_id.id)]):
            budget.write(vals)
            return
        low = _low_cap(budget, budget.limit_amount, None, now)
        if low and not budget.alert_low_cap:
            family._notify_users(owner, _("A shared family budget has used at least 80% of its total limit."))
        markers, newly_low = _period_alerts(budget, now)
        if newly_low:
            family._notify_users(owner, _("A shared family budget is approaching a periodic spending limit."))
        budget.write(dict(vals, alert_low_cap=low, alert_periods=markers))

    @api.model
    def _cron_budget_alerts(self):
        now = fields.Datetime.now()
        budgets = self.sudo()
        domain = [("enabled", "=", True), ("family_id.archived", "=", False),
                  ("scope_id.approved", "=", True)]
        for budget in _scan_records(budgets, domain):
            budget._check_budget_alerts(now)
            if not self.env["ir.cron"]._commit_progress(1):
                break
