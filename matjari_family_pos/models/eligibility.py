from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.matjari_family_commerce.models.limits import period_summary


class FamilyGrant(models.Model):
    _inherit = "matjari.family.grant"

    @api.model
    def _family_pos_eligibility(self, grant_id, config_id, product_ids):
        """Authenticated member preview only, not an authorization or reservation."""
        actor = self.env["matjari.family"]._actor()
        grant = self.sudo().with_context({}).search([
            ("id", "=", grant_id), ("member_id.user_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Purchase permission unavailable."))
        config = self.env["pos.config"].sudo().with_context({}).search([
            ("id", "=", config_id), ("company_id", "=", grant.company_id.id)], limit=1)
        if not config or config.currency_id != grant.currency_id:
            raise AccessError(_("Point of sale unavailable for this permission."))
        if not isinstance(product_ids, list) or not 1 <= len(product_ids) <= 100:
            raise ValidationError(_("Select between 1 and 100 products."))
        products = grant._products(config.company_id, product_ids)
        grant._check_purchase_policy(actor, config.company_id, products)
        if any(not p.available_in_pos or p.type == "combo" for p in products):
            raise ValidationError(_("Product unavailable in this point of sale preview."))
        if config.iface_available_categ_ids:
            # Native category tree; avoid assuming category equality implies descendants.
            categories = self.env["pos.category"].sudo().with_context({}).search([
                ("id", "child_of", config.iface_available_categ_ids.ids)])
            if any(not (p.pos_categ_ids & categories) for p in products):
                raise ValidationError(_("Product category unavailable in this point of sale."))
        caps = [grant.limit_amount - grant._used()]
        if not grant._single_purchase_summary()["available"]:
            caps.append(0)
        limits = grant._purchase_limits_summary()
        if limits["per_purchase_limit"] is not None:
            caps.append(limits["per_purchase_limit"])
        if limits["daily_remaining_count"] == 0:
            caps.append(0)
        caps += [v["remaining"] for v in period_summary(grant).values() if v["limit"] is not None]
        budget = self.env["matjari.family.budget"].sudo().with_context({}).search([
            ("family_id", "=", grant.member_id.family_id.id), ("scope_id", "=", grant.scope_id.id),
            ("enabled", "=", True)], limit=1)
        if budget:
            if budget.currency_id != grant.currency_id:
                raise ValidationError(_("Shared budget currency mismatch."))
            caps.append(budget.limit_amount - budget._used())
            caps += [v["remaining"] for v in period_summary(budget).values() if v["limit"] is not None]
        return {"eligible_products": products.ids, "currency": grant.currency_id.name,
                "maximum_additional_amount": grant.currency_id.round(max(0, min(caps))),
                "session_open": bool(config.current_session_id.state == "opened"),
                "checked_at": str(fields.Datetime.now()), "authorization": False,
                "reservation": False, "checkout_supported": False}
