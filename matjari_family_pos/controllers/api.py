from odoo import http
from odoo.http import request
from odoo.addons.matjari_family.controllers.api import record_id


class FamilyPosAPI(http.Controller):
    @http.route("/family/v1/pos/eligibility", type="jsonrpc", auth="user", methods=["POST"])
    def eligibility(self, grant_id, config_id, product_ids):
        return request.env["matjari.family.grant"]._family_pos_eligibility(
            record_id(grant_id), record_id(config_id), product_ids)
