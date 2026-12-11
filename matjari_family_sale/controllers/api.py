from odoo import http
from odoo.http import request
from odoo.addons.matjari_family.controllers.api import record_id


class FamilySaleAPI(http.Controller):
    @http.route("/family/v1/sale/quote", type="jsonrpc", auth="user", methods=["POST"])
    def quote(self, grant_id, request_key, lines):
        return request.env["sale.order"]._family_quote(record_id(grant_id), request_key, lines)

    @http.route("/family/v1/sale/orders", type="jsonrpc", auth="user", methods=["POST"])
    def orders(self, before_id=None):
        return request.env["sale.order"]._family_own_orders(
            record_id(before_id) if before_id is not None else None)
