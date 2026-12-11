from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import float_compare

from .commerce import amount_value
from .limits import period_domain, period_values, period_summary


class FamilyBudget(models.Model):
    _name = "matjari.family.budget"
    _description = "Shared family merchant spending cap"
    _inherit = ["mail.thread"]

    family_id = fields.Many2one("matjari.family", required=True, ondelete="restrict", index=True)
    scope_id = fields.Many2one("matjari.family.merchant.scope", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one("res.company", related="scope_id.company_id", store=True)
    currency_id = fields.Many2one("res.currency", required=True, ondelete="restrict")
    limit_amount = fields.Monetary(required=True, tracking=True)
    daily_limit = fields.Monetary(default=0, tracking=True)
    weekly_limit = fields.Monetary(default=0, tracking=True)
    monthly_limit = fields.Monetary(default=0, tracking=True)
    enabled = fields.Boolean(default=True, tracking=True)
    _unique_budget = models.Constraint("UNIQUE(family_id, scope_id)", "Family merchant budget already exists.")

    def _used(self, period=None, now=None):
        self.ensure_one()
        rows = self.env["matjari.family.spend"].sudo().search([
            ("grant_id.member_id.family_id", "=", self.family_id.id),
            ("grant_id.scope_id", "=", self.scope_id.id),
            ("state", "in", ["reserved", "posted"])]
            + period_domain(period, now or self.env.cr.now()))
        if any(row.currency_id != self.currency_id for row in rows):
            raise ValidationError(_("Historical commitments use another currency."))
        return self.currency_id.round(sum(row.amount - row.refunded_amount for row in rows))

    @api.model
    def _owned_scope(self, family_id, scope_id):
        family = self.env["matjari.family"]._owned(family_id)
        scope = self.env["matjari.family.merchant.scope"].sudo().search([
            ("id", "=", scope_id), ("sponsor_id", "=", family.owner_id.id)], limit=1)
        if not scope:
            raise AccessError(_("Merchant not available."))
        return family, scope

    def _summary(self):
        self.ensure_one()
        used = self._used()
        return {"id": self.id, "enabled": self.enabled, "limit": self.limit_amount,
                "currency": self.currency_id.name, "used": used,
                "periods": period_summary(self), "period_timezone": "UTC",
                "remaining": self.currency_id.round(max(0, self.limit_amount - used)) if self.enabled else None}

    @api.model
    def _set_periodic_limits(self, family_id, scope_id, limits):
        family, scope = self._owned_scope(family_id, scope_id)
        family._lock()
        scope._lock()
        budget = self.sudo().search([("family_id", "=", family.id),
            ("scope_id", "=", scope.id)], limit=1)
        if not budget or not budget.enabled or not scope.approved:
            raise ValidationError(_("Enable an approved shared budget first."))
        budget.write(period_values(budget, limits, amount_value))
        return budget._summary()

    @api.model
    def _get_budget(self, family_id, scope_id):
        family, scope = self._owned_scope(family_id, scope_id)
        budget = self.sudo().search([("family_id", "=", family.id), ("scope_id", "=", scope.id)], limit=1)
        return budget._summary() if budget else {"enabled": False, "limit": None,
                                               "currency": scope.company_id.currency_id.name}

    @api.model
    def _set_budget(self, family_id, scope_id, limit):
        family, scope = self._owned_scope(family_id, scope_id)
        family._lock()
        scope._lock()
        budget = self.sudo().search([("family_id", "=", family.id), ("scope_id", "=", scope.id)], limit=1)
        if limit is None:
            if budget:
                budget.write({"enabled": False})
                return budget._summary()
            return {"enabled": False, "limit": None, "currency": scope.company_id.currency_id.name}
        if not scope.approved:
            raise AccessError(_("Merchant approval required."))
        currency = scope.company_id.currency_id
        amount = amount_value(limit, currency)
        if budget and budget.currency_id != currency:
            raise ValidationError(_("Shared budget currency cannot be changed."))
        if not budget:
            budget = self.sudo().create({"family_id": family.id, "scope_id": scope.id,
                                        "currency_id": currency.id, "limit_amount": amount,
                                        "enabled": True})
        if float_compare(amount, budget._used(), precision_rounding=currency.rounding) < 0:
            raise ValidationError(_("Shared limit cannot be below used funds."))
        budget.write({"limit_amount": amount, "enabled": True})
        return budget._summary()
