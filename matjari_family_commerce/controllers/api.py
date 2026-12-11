from odoo import http
from odoo.http import request
from odoo.addons.matjari_family.controllers.api import record_id


class FamilyCommerceAPI(http.Controller):
    @http.route("/family/v1/commerce/scopes", type="jsonrpc", auth="user", methods=["POST"])
    def scopes(self, family_id):
        return request.env["matjari.family.grant"]._scopes(record_id(family_id))

    @http.route("/family/v1/commerce/catalog", type="jsonrpc", auth="user", methods=["POST"])
    def catalog(self, family_id, scope_id, query="", offset=0, category_id=None):
        return request.env["matjari.family.grant"]._catalog(record_id(family_id), record_id(scope_id), query, offset,
            record_id(category_id) if category_id is not None else None)

    @http.route("/family/v1/commerce/catalog/categories", type="jsonrpc", auth="user", methods=["POST"])
    def catalog_categories(self, family_id, scope_id, parent_id=None, after_id=0):
        return request.env["matjari.family.grant"]._catalog_categories(record_id(family_id), record_id(scope_id),
            record_id(parent_id) if parent_id is not None else None, after_id)

    @http.route("/family/v1/commerce/grants", type="jsonrpc", auth="user", methods=["POST"])
    def grants(self, family_id):
        return request.env["matjari.family.grant"]._list_grants(record_id(family_id))

    @http.route("/family/v1/commerce/grant", type="jsonrpc", auth="user", methods=["POST"])
    def grant(self, membership_id, scope_id, starts_at, ends_at, limit, mode, product_ids):
        return {"id": request.env["matjari.family.grant"]._configure(record_id(membership_id),
            record_id(scope_id), starts_at, ends_at, limit, mode, product_ids)}

    @http.route("/family/v1/commerce/revoke", type="jsonrpc", auth="user", methods=["POST"])
    def revoke(self, grant_id):
        return request.env["matjari.family.grant"]._revoke(record_id(grant_id))

    @http.route("/family/v1/commerce/history", type="jsonrpc", auth="user", methods=["POST"])
    def history(self, grant_id, before_id=None):
        return request.env["matjari.family.grant"]._history(record_id(grant_id),
            record_id(before_id) if before_id is not None else None)

    @http.route("/family/v1/commerce/budget", type="jsonrpc", auth="user", methods=["POST"])
    def budget(self, family_id, scope_id):
        return request.env["matjari.family.budget"]._get_budget(record_id(family_id), record_id(scope_id))

    @http.route("/family/v1/commerce/budget/set", type="jsonrpc", auth="user", methods=["POST"])
    def set_budget(self, family_id, scope_id, limit):
        return request.env["matjari.family.budget"]._set_budget(record_id(family_id), record_id(scope_id), limit)

    @http.route("/family/v1/commerce/grant/periods", type="jsonrpc", auth="user", methods=["POST"])
    def grant_periods(self, grant_id, limits):
        return request.env["matjari.family.grant"]._set_periodic_limits(record_id(grant_id), limits)

    @http.route("/family/v1/commerce/budget/periods", type="jsonrpc", auth="user", methods=["POST"])
    def budget_periods(self, family_id, scope_id, limits):
        return request.env["matjari.family.budget"]._set_periodic_limits(
            record_id(family_id), record_id(scope_id), limits)

    @http.route("/family/v1/commerce/limit_requests", type="jsonrpc", auth="user", methods=["POST"])
    def limit_requests(self, before_id=None):
        return request.env["matjari.family.limit.request"]._list_requests(
            record_id(before_id) if before_id is not None else None)

    @http.route("/family/v1/commerce/limit_requests/submit", type="jsonrpc", auth="user", methods=["POST"])
    def submit_limit_request(self, grant_id, kind, proposed, reason=""):
        return request.env["matjari.family.limit.request"]._submit(record_id(grant_id), kind, proposed, reason)

    @http.route("/family/v1/commerce/limit_requests/decide", type="jsonrpc", auth="user", methods=["POST"])
    def decide_limit_request(self, request_id, accept):
        return request.env["matjari.family.limit.request"]._decide(record_id(request_id), accept)

    @http.route("/family/v1/commerce/limit_requests/withdraw", type="jsonrpc", auth="user", methods=["POST"])
    def withdraw_limit_request(self, request_id):
        return request.env["matjari.family.limit.request"]._withdraw(record_id(request_id))

    @http.route("/family/v1/commerce/grant/purchase_limits", type="jsonrpc", auth="user", methods=["POST"])
    def purchase_limits(self, grant_id, per_purchase, daily_count):
        return request.env["matjari.family.grant"]._set_purchase_limits(
            record_id(grant_id), per_purchase, daily_count)

    @http.route("/family/v1/commerce/grant/purchase_rules", type="jsonrpc", auth="user", methods=["POST"])
    def purchase_rules(self, grant_id, schedule, category_mode, category_ids):
        return request.env["matjari.family.grant"]._set_purchase_rules(
            record_id(grant_id), schedule, category_mode, category_ids)

    @http.route("/family/v1/commerce/grant/approval_required", type="jsonrpc", auth="user", methods=["POST"])
    def approval_required(self, grant_id, required):
        return request.env["matjari.family.grant"]._set_approval_required(record_id(grant_id), required)

    @http.route("/family/v1/commerce/purchase_approvals", type="jsonrpc", auth="user", methods=["POST"])
    def purchase_approvals(self, before_id=None):
        return request.env["matjari.family.purchase.approval"]._list_purchases(
            record_id(before_id) if before_id is not None else None)

    @http.route("/family/v1/commerce/purchase_approvals/decide", type="jsonrpc", auth="user", methods=["POST"])
    def purchase_decide(self, request_id, accept):
        return request.env["matjari.family.purchase.approval"]._decide_purchase(record_id(request_id), accept)

    @http.route("/family/v1/commerce/purchase_approvals/withdraw", type="jsonrpc", auth="user", methods=["POST"])
    def purchase_withdraw(self, request_id):
        return request.env["matjari.family.purchase.approval"]._withdraw_purchase(record_id(request_id))

    @http.route("/family/v1/commerce/report", type="jsonrpc", auth="user", methods=["POST"])
    def report(self, family_id, start_date, end_date, membership_id=None,
               company_id=None, product_id=None, before_id=None):
        def optional(value):
            return record_id(value) if value is not None else None
        return request.env["matjari.family.spend"]._family_report(
            record_id(family_id), start_date, end_date, optional(membership_id),
            optional(company_id), optional(product_id), optional(before_id))

    @http.route("/family/v1/commerce/grant/single_purchase", type="jsonrpc", auth="user", methods=["POST"])
    def single_purchase(self, grant_id, enabled, rearm=False):
        return request.env["matjari.family.grant"]._set_single_purchase(
            record_id(grant_id), enabled, rearm)

    @http.route("/family/v1/commerce/grant/activity", type="jsonrpc", auth="user", methods=["POST"])
    def grant_activity(self, grant_id, before_id=None):
        return request.env["matjari.family.grant"]._policy_history(record_id(grant_id),
            record_id(before_id) if before_id is not None else None)
