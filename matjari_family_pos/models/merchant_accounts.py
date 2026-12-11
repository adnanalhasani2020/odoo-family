from odoo import api, models


class MerchantScope(models.Model):
    _inherit = "matjari.family.merchant.scope"

    @api.model
    def _family_merchant_evidence(self, sponsor, company_id=None, after_company_id=0):
        result = super()._family_merchant_evidence(sponsor, company_id, after_company_id)
        partner_id = sponsor.sudo().partner_id.id
        if not partner_id:
            return result
        domain = [("partner_id", "=", partner_id), ("company_id", ">", after_company_id),
                  ("state", "in", ["paid", "done"]), ("amount_total", ">", 0),
                  ("is_refund", "=", False)]
        if company_id is not None:
            domain.append(("company_id", "=", company_id))
        groups = self.env["pos.order"].sudo().with_context({})._read_group(domain, ["company_id"])
        return result | {company.id for (company,) in groups if company}
