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

    @http.route("/family/v1/sale/history", type="jsonrpc", auth="user", methods=["POST"])
    def history(self, family_id, before_id=None):
        return request.env["sale.order"]._family_order_history(record_id(family_id),
            record_id(before_id) if before_id is not None else None)

    @http.route("/family/v1/sale/merchant_accounts", type="jsonrpc", auth="user", methods=["POST"])
    def merchant_accounts(self, family_id, after_company_id=0):
        return request.env["matjari.family.merchant.scope"]._family_merchant_accounts(
            record_id(family_id), after_company_id)

    @http.route("/family/v1/sale/merchant_accounts/request", type="jsonrpc", auth="user", methods=["POST"])
    def merchant_request(self, family_id, company_id):
        return request.env["matjari.family.merchant.scope"]._family_request_merchant(
            record_id(family_id), record_id(company_id))

    @http.route("/family/v1/sale/purchase_approval", type="jsonrpc", auth="user", methods=["POST"])
    def purchase_approval(self, order_id):
        return request.env["sale.order"]._family_request_purchase(record_id(order_id))
