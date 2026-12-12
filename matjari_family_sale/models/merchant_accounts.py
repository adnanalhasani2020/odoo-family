from odoo import api, models, _
from odoo.exceptions import AccessError, ValidationError


class MerchantScope(models.Model):
    _inherit = "matjari.family.merchant.scope"

    @api.model
    def _family_merchant_evidence(self, sponsor, company_id=None, after_company_id=0):
        """Native commercial relationship evidence, not credit authorization.

        Use the exact verified user's partner, never a phone/name match,
        commercial-parent expansion, an arbitrary client partner ID, or a
        copied customer/account table. Trusted marketplace adapters may extend
        this hook using their existing authoritative relationship records.
        """
        partner_id = sponsor.sudo().partner_id.id
        if not partner_id:
            return set()
        domain = [("partner_id", "=", partner_id), ("company_id", "in", self.env["res.company"].sudo().with_context({}).search([("id", ">", after_company_id), ("active", "=", True)]).ids)]
        if company_id is not None:
            domain.append(("company_id", "=", company_id))
        # Clear client context and aggregate only merchant identities.
        orders = self.env["sale.order"].sudo().with_context({})
        invoices = self.env["account.move"].sudo().with_context({})
        # Explicit native record lookup avoids group-by behavior differences.
        sales = orders.search_fetch(domain + [("state", "=", "sale")], ["company_id"])
        posted = invoices.search_fetch(domain + [
            ("state", "=", "posted"), ("move_type", "=", "out_invoice")], ["company_id"])
        return set((sales.company_id | posted.company_id).ids)

    @api.model
    def _family_merchant_accounts(self, family_id, after_company_id=0):
        family = self.env["matjari.family"]._owned(family_id)
        if type(after_company_id) is not int or not 0 <= after_company_id <= 2147483647:
            raise ValidationError(_("Invalid pagination cursor."))
        if family.archived:
            return {"rows": [], "next_after_company_id": None}
        sponsor = family.owner_id
        scopes = self.sudo().with_context({}).search([
            ("sponsor_id", "=", sponsor.id), ("company_id", "in", self.env["res.company"].sudo().with_context({}).search([("id", ">", after_company_id), ("active", "=", True)]).ids)])
        scope_by_company = {scope.company_id.id: scope for scope in scopes}
        evidenced = self._family_merchant_evidence(sponsor, after_company_id=after_company_id)
        ids = sorted(evidenced | set(scope_by_company))
        companies = self.env["res.company"].sudo().with_context({}).browse(ids[:51]).exists()
        rows = []
        for company in companies[:50]:
            scope = scope_by_company.get(company.id)
            approved = bool(scope and scope.approved)
            rows.append({"company_id": company.id, "merchant": company.name,
                         "currency": company.currency_id.name, "scope_id": scope.id if scope else None,
                         "has_purchase_history": company.id in evidenced,
                         "approved": approved,
                         "status": "approved" if approved else ("not_approved" if scope else "available"),
                         "can_request": company.id in evidenced and not scope})
        return {"rows": rows, "next_after_company_id": rows[-1]["company_id"]
                if len(companies) > 50 and rows else None}

    @api.model
    def _family_request_merchant(self, family_id, company_id):
        """Request approval using the existing scope, never create a customer."""
        family = self.env["matjari.family"]._owned(family_id)
        family._lock()
        if family.archived:
            raise AccessError(_("Archived family."))
        sponsor = family.owner_id
        company = self.env["res.company"].sudo().with_context({}).search([
            ("id", "=", company_id), ("active", "=", True)], limit=1)
        if not company:
            raise AccessError(_("Merchant not available."))
        scopes = self.sudo().with_context({})
        existing = scopes.search([("sponsor_id", "=", sponsor.id),
                                  ("company_id", "=", company_id)], limit=1)
        if existing:
            return {"scope_id": existing.id, "approved": existing.approved,
                    "status": "approved" if existing.approved else "not_approved"}
        if company_id not in self._family_merchant_evidence(sponsor, company_id=company_id):
            raise AccessError(_("No eligible existing merchant relationship."))
        # The evidence check authorizes this narrowly scoped create only.
        # An existing scope's approval is never changed by a platform owner.
        scope = scopes.with_context(allowed_company_ids=[company.id]).with_company(company).create({
            "company_id": company.id, "sponsor_id": sponsor.id, "approved": False})
        return {"scope_id": scope.id, "approved": False, "status": "not_approved"}
