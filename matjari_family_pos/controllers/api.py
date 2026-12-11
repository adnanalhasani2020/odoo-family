from odoo import http
from odoo.http import request
from odoo.exceptions import ValidationError
from odoo import _
from odoo.addons.matjari_family.controllers.api import record_id


class FamilyPosAPI(http.Controller):
    @http.route("/family/v1/pos/eligibility", type="jsonrpc", auth="user", methods=["POST"])
    def eligibility(self, grant_id, config_id, product_ids):
        return request.env["matjari.family.grant"]._family_pos_eligibility(
            record_id(grant_id), record_id(config_id), product_ids)

    @http.route("/family/v1/pos/checkout/preview", type="jsonrpc", auth="user", methods=["POST"])
    def checkout_preview(self, order_id, code):
        return request.env["pos.order"]._family_pos_consent(record_id(order_id), code)

    @http.route("/family/v1/pos/checkout/accept", type="jsonrpc", auth="user", methods=["POST"])
    def checkout_accept(self, order_id, code, digest):
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValidationError(_("Confirm the current order details."))
        return request.env["pos.order"]._family_pos_consent(record_id(order_id), code, digest)

    @http.route("/family/v1/pos/checkout/decline", type="jsonrpc", auth="user", methods=["POST"])
    def checkout_decline(self, order_id, code):
        return request.env["pos.order"]._family_pos_decline(record_id(order_id), code)

    @http.route("/family/v1/pos/checkout/history", type="jsonrpc", auth="user", methods=["POST"])
    def checkout_history(self, before_id=None):
        return request.env["pos.order"]._family_pos_history(
            record_id(before_id) if before_id is not None else None)
