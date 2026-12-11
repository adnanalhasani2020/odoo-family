import re
from datetime import timedelta
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import float_compare
from .commerce import amount_value


class PurchaseApproval(models.Model):
    _name = "matjari.family.purchase.approval"
    _description = "Single-use family purchase consent"
    _order = "id desc"

    grant_id = fields.Many2one("matjari.family.grant", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one("res.company", related="grant_id.company_id", store=True)
    currency_id = fields.Many2one("res.currency", related="grant_id.currency_id", store=True)
    reference = fields.Char(required=True, index=True)
    digest = fields.Char(required=True)
    details = fields.Json(default=dict)
    amount = fields.Monetary(required=True)
    product_ids = fields.Many2many("product.product")
    state = fields.Selection([("pending", "Pending"), ("approved", "Approved"),
        ("rejected", "Rejected"), ("withdrawn", "Withdrawn"), ("obsolete", "Obsolete"),
        ("consumed", "Consumed")], required=True, default="pending", index=True)
    expires_at = fields.Datetime(required=True)
    decision_at = fields.Datetime()
    decision_by = fields.Many2one("res.users", ondelete="restrict")
    consumed_at = fields.Datetime()
    _unique_document = models.Constraint("UNIQUE(grant_id, reference)", "Purchase consent already exists.")

    def _summary(self):
        self.ensure_one()
        return {"id": self.id, "grant_id": self.grant_id.id, "reference": self.reference,
                "member": self.grant_id.member_id.user_id.name, "merchant": self.company_id.name,
                "amount": self.amount, "currency": self.currency_id.name,
                "products": [{"id": p.id, "name": p.display_name} for p in self.product_ids],
                "details": self.details or {},
                "state": "expired" if self.state in ("pending", "approved") and self.expires_at <= fields.Datetime.now() else self.state,
                "expires_at": str(self.expires_at), "decision_at": str(self.decision_at or ""),
                "consumed_at": str(self.consumed_at or "")}

    @api.model
    def _request_document(self, grant, buyer, products, amount, reference, digest, expires_at=None, details=None):
        actor = self.env["matjari.family"]._actor()
        if actor.id != buyer.id or not re.fullmatch(r"(sale.order|pos.order):[0-9]+", reference or "") or not re.fullmatch(r"[a-f0-9]{64}", digest or ""):
            raise AccessError(_("Invalid purchase consent request."))
        grant = grant.sudo()
        grant.member_id.family_id._lock()
        grant.invalidate_recordset()
        grant.scope_id._lock()
        grant._check_purchase_policy(buyer, grant.company_id, products)
        value = amount_value(amount, grant.currency_id)
        now = fields.Datetime.now()
        rows = self.sudo()
        existing = rows.search([("grant_id", "=", grant.id), ("reference", "=", reference)], limit=1)
        if existing:
            if existing.digest != digest:
                raise ValidationError(_("Document changed; create a new purchase request."))
            return existing._summary()
        grant._check_purchase_limits(value)
        if float_compare(grant._used() + value, grant.limit_amount, precision_rounding=grant.currency_id.rounding) > 0:
            raise ValidationError(_("Spending limit exceeded."))
        grant._check_periodic_caps(value)
        grant._check_shared_cap(value)
        if rows.search_count([("grant_id", "=", grant.id), ("create_date", ">=", now - timedelta(hours=24))]) >= 30:
            raise ValidationError(_("Too many recent purchase requests."))
        expiry = min(now + timedelta(hours=24), grant.ends_at, expires_at or grant.ends_at)
        if expiry <= now:
            raise ValidationError(_("Purchase request expired."))
        row = rows.create({"grant_id": grant.id, "reference": reference, "digest": digest,
                           "amount": value, "product_ids": [(6, 0, products.ids)], "expires_at": expiry,
                           "details": details or {}})
        self.env["matjari.family.limit.request"]._notify(grant.member_id.family_id.owner_id,
            _("A family purchase requires your approval."))
        return row._summary()

    @api.model
    def _decide_purchase(self, request_id, accept):
        actor = self.env["matjari.family"]._actor()
        if type(accept) is not bool:
            raise ValidationError(_("Expected a boolean decision."))
        row = self.sudo().search([("id", "=", request_id),
            ("grant_id.member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not row:
            raise AccessError(_("Purchase request unavailable."))
        grant = row.grant_id
        grant.member_id.family_id._lock()
        row.invalidate_recordset()
        if row.state != "pending" or row.expires_at <= fields.Datetime.now():
            raise ValidationError(_("Purchase request no longer pending."))
        if accept:
            grant.invalidate_recordset()
            grant.scope_id._lock()
            grant._check_purchase_policy(grant.member_id.user_id, grant.company_id, row.product_ids)
        row.write({"state": "approved" if accept else "rejected", "decision_by": actor.id,
                   "decision_at": fields.Datetime.now()})
        self.env["matjari.family.limit.request"]._notify(grant.member_id.user_id,
            _("A decision has been made on your family purchase."))
        return row._summary()

    @api.model
    def _withdraw_purchase(self, request_id):
        actor = self.env["matjari.family"]._actor()
        row = self.sudo().search([("id", "=", request_id), ("grant_id.member_id.user_id", "=", actor.id)], limit=1)
        if not row:
            raise AccessError(_("Purchase request unavailable."))
        row.grant_id.member_id.family_id._lock()
        row.invalidate_recordset()
        if row.state not in ("pending", "approved"):
            raise ValidationError(_("Purchase consent cannot be withdrawn."))
        row.write({"state": "withdrawn", "decision_at": fields.Datetime.now(), "decision_by": actor.id})
        return row._summary()

    @api.model
    def _list_purchases(self, before_id=None):
        actor = self.env["matjari.family"]._actor()
        domain = ["|", ("grant_id.member_id.user_id", "=", actor.id),
                       ("grant_id.member_id.family_id.owner_id", "=", actor.id)]
        if before_id:
            domain.append(("id", "<", before_id))
        rows = self.sudo().search(domain, limit=51, order="id desc")
        return {"rows": [row._summary() for row in rows[:50]],
                "next_before_id": rows[49].id if len(rows) > 50 else None}

    @api.model
    def _consume_document(self, grant, reference, digest, amount, products):
        row = self.sudo().search([("grant_id", "=", grant.id), ("reference", "=", reference)], limit=1)
        if not grant.require_purchase_approval and not row:
            return
        if (not row or row.state != "approved" or row.expires_at <= fields.Datetime.now()
                or not digest or row.digest != digest or row.amount != amount
                or set(row.product_ids.ids) != set(products)):
            raise AccessError(_("Fresh owner approval required for this exact purchase."))
        row.write({"state": "consumed", "consumed_at": fields.Datetime.now()})
