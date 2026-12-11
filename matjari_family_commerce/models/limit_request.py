from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import float_compare

from .commerce import amount_value
from ..periods import PERIODS

CAP_FIELDS = {"total": "limit_amount", **PERIODS}
POLICY_FIELDS = set(CAP_FIELDS.values()) | {"revoked", "starts_at", "ends_at", "mode", "product_ids", "per_purchase_limit", "daily_purchase_count", "schedule", "category_mode", "category_ids", "require_purchase_approval"}


class FamilyLimitRequest(models.Model):
    _name = "matjari.family.limit.request"
    _description = "Family spending limit increase request"
    _order = "id desc"

    grant_id = fields.Many2one("matjari.family.grant", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one("res.company", related="grant_id.company_id", store=True)
    currency_id = fields.Many2one("res.currency", related="grant_id.currency_id", store=True)
    kind = fields.Selection([("total", "Cumulative"), ("daily", "Daily"),
        ("weekly", "Weekly"), ("monthly", "Monthly")], required=True)
    old_limit = fields.Monetary(required=True)
    requested_limit = fields.Monetary(required=True)
    reason = fields.Char()
    state = fields.Selection([("pending", "Pending"), ("approved", "Approved"),
        ("rejected", "Rejected"), ("withdrawn", "Withdrawn"), ("obsolete", "Obsolete")],
        default="pending", required=True, index=True)
    expires_at = fields.Datetime(required=True)
    decision_at = fields.Datetime()
    decision_by = fields.Many2one("res.users", ondelete="restrict")

    def _summary(self):
        self.ensure_one()
        expired = self.state == "pending" and self.expires_at <= fields.Datetime.now()
        return {"id": self.id, "grant_id": self.grant_id.id, "kind": self.kind,
                "merchant": self.company_id.name, "member": self.grant_id.member_id.user_id.name,
                "old_limit": self.old_limit, "requested_limit": self.requested_limit,
                "currency": self.currency_id.name, "reason": self.reason or "",
                "state": "expired" if expired else self.state,
                "created_at": str(self.create_date), "expires_at": str(self.expires_at),
                "decision_at": str(self.decision_at or "")}

    def _active_grant(self, grant):
        grant.invalidate_recordset()
        grant.member_id.invalidate_recordset()
        grant.scope_id._lock()
        now = fields.Datetime.now()
        owner = grant.member_id.family_id.owner_id
        if (grant.revoked or grant.member_id.state != "active" or not grant.scope_id.approved
                or not grant.starts_at <= now < grant.ends_at
                or not owner.active or not grant.member_id.user_id.active
                or grant.currency_id != grant.company_id.currency_id
                or not self.env["matjari.phone.identity"].sudo().search_count([("user_id", "=", owner.id)])
                or not self.env["matjari.phone.identity"].sudo().search_count([("user_id", "=", grant.member_id.user_id.id)])):
            raise ValidationError(_("Active verified purchase permission required."))

    def _notify(self, recipient, message):
        # Native Odoo notification; no new delivery engine or private financial
        # details in email. The recipient opens the authenticated family API.
        if recipient.active:
            self.env["mail.thread"].sudo().with_context(mail_notify_force_send=False).message_notify(
                partner_ids=recipient.partner_id.ids, subject=_("Family permissions"), body=message)

    @api.model
    def _submit(self, grant_id, kind, proposed, reason=""):
        actor = self.env["matjari.family"]._actor()
        if not isinstance(kind, str) or kind not in CAP_FIELDS or not isinstance(reason, str) or len(reason) > 240:
            raise ValidationError(_("Invalid increase request."))
        grant = self.env["matjari.family.grant"].sudo().search([
            ("id", "=", grant_id), ("member_id.user_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Permission not available."))
        grant.member_id.family_id._lock()
        self._active_grant(grant)
        current = grant[CAP_FIELDS[kind]]
        value = amount_value(proposed, grant.currency_id)
        if not current or float_compare(value, current, precision_rounding=grant.currency_id.rounding) <= 0:
            raise ValidationError(_("Request a higher enabled limit."))
        now = fields.Datetime.now()
        rows = self.sudo().search([("grant_id", "=", grant.id), ("state", "=", "pending")])
        rows.filtered(lambda row: row.expires_at <= now).write({"state": "obsolete", "decision_at": now})
        pending = rows.filtered(lambda row: row.state == "pending")
        if pending:
            if len(pending) == 1 and pending.kind == kind and pending.requested_limit == value and (pending.reason or "") == reason.strip():
                return pending._summary()
            raise ValidationError(_("An increase request is already pending."))
        # Bounded notification traffic, including rejected and withdrawn requests.
        if self.sudo().search_count([("grant_id.member_id.user_id", "=", actor.id),
                ("create_date", ">=", now - timedelta(hours=24))]) >= 5:
            raise ValidationError(_("Too many recent increase requests."))
        row = self.sudo().create({"grant_id": grant.id, "kind": kind, "old_limit": current,
                                 "requested_limit": value, "reason": reason.strip(),
                                 "expires_at": min(now + timedelta(hours=24), grant.ends_at)})
        row._notify(grant.member_id.family_id.owner_id, _("A family member has requested a spending limit increase."))
        return row._summary()

    @api.model
    def _decide(self, request_id, accept):
        actor = self.env["matjari.family"]._actor()
        if type(accept) is not bool:
            raise ValidationError(_("Expected a boolean decision."))
        row = self.sudo().search([("id", "=", request_id),
            ("grant_id.member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not row:
            raise AccessError(_("Request not available."))
        grant = row.grant_id
        grant.member_id.family_id._lock()
        row.invalidate_recordset()
        now = fields.Datetime.now()
        if row.state != "pending" or row.expires_at <= now:
            raise ValidationError(_("Request no longer pending."))
        if accept:
            self._active_grant(grant)
            field = CAP_FIELDS[row.kind]
            if grant[field] != row.old_limit:
                raise ValidationError(_("Limit has changed; request a new increase."))
            used = grant._used(None if row.kind == "total" else row.kind)
            if float_compare(row.requested_limit, used, precision_rounding=grant.currency_id.rounding) < 0:
                raise ValidationError(_("Requested limit is below current usage."))
        row.write({"state": "approved" if accept else "rejected",
                   "decision_at": now, "decision_by": actor.id})
        if accept:
            grant._log(actor, "approve_limit_request", {field: row.requested_limit, "request_id": row.id})
            grant.write({field: row.requested_limit})
        row._notify(grant.member_id.user_id, _("A decision has been made on your family spending limit request."))
        return row._summary()

    @api.model
    def _withdraw(self, request_id):
        actor = self.env["matjari.family"]._actor()
        row = self.sudo().search([("id", "=", request_id),
            ("grant_id.member_id.user_id", "=", actor.id)], limit=1)
        if not row:
            raise AccessError(_("Request not available."))
        row.grant_id.member_id.family_id._lock()
        row.invalidate_recordset()
        if row.state != "pending":
            raise ValidationError(_("Request no longer pending."))
        row.write({"state": "withdrawn", "decision_at": fields.Datetime.now(), "decision_by": actor.id})
        return row._summary()

    @api.model
    def _list_requests(self, before_id=None):
        actor = self.env["matjari.family"]._actor()
        domain = ["|", ("grant_id.member_id.user_id", "=", actor.id),
                       ("grant_id.member_id.family_id.owner_id", "=", actor.id)]
        if before_id:
            domain.append(("id", "<", before_id))
        rows = self.sudo().search(domain, limit=51, order="id desc")
        return {"rows": [row._summary() for row in rows[:50]],
                "next_before_id": rows[49].id if len(rows) > 50 else None}


class Grant(models.Model):
    _inherit = "matjari.family.grant"

    def write(self, vals):
        # Existing grant mutations are serialized by the family service.
        # Invalidate outstanding consent whenever the underlying policy changes.
        if POLICY_FIELDS.intersection(vals):
            self.check_access("write")
            self.env["matjari.family.purchase.approval"].sudo().search([
                ("grant_id", "in", self.ids), ("state", "in", ["pending", "approved"])]).write({"state": "obsolete"})
            requests = self.env["matjari.family.limit.request"].sudo().search([
                ("grant_id", "in", self.ids), ("state", "=", "pending")])
            requests.write({"state": "obsolete", "decision_at": fields.Datetime.now(),
                            "decision_by": self.env.uid})
        return super().write(vals)


class Scope(models.Model):
    _inherit = "matjari.family.merchant.scope"

    def write(self, vals):
        # A withdrawn merchant approval must not leave reusable old consent.
        if "approved" in vals:
            self.check_access("write")
            changed = self.filtered(lambda scope: scope.approved != bool(vals["approved"]))
            if changed:
                # Preserve the family -> merchant lock order of checkout.
                families = self.env["matjari.family"].sudo().search([
                    ("owner_id", "in", changed.sponsor_id.ids)], order="id")
                for family in families:
                    family._lock()
                result = super().write(vals)
                self.env["matjari.family.purchase.approval"].sudo().search([
                    ("grant_id.scope_id", "in", changed.ids), ("state", "in", ["pending", "approved"])]).write({"state": "obsolete"})
                pending = self.env["matjari.family.limit.request"].sudo().search([
                    ("grant_id.scope_id", "in", changed.ids), ("state", "=", "pending")])
                pending.write({"state": "obsolete", "decision_at": fields.Datetime.now(),
                               "decision_by": self.env.uid})
                return result
        return super().write(vals)
