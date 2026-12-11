from odoo import http
from odoo.http import request
from odoo.exceptions import ValidationError


def record_id(value):
    if type(value) is not int or not 0 < value <= 2147483647:
        raise ValidationError("Invalid record ID")
    return value


class FamilyAPI(http.Controller):
    @http.route("/family/v1/list", type="jsonrpc", auth="user", methods=["POST"])
    def list_families(self):
        return request.env["matjari.family"]._list_for_actor()

    @http.route("/family/v1/create", type="jsonrpc", auth="user", methods=["POST"])
    def create_family(self, name):
        return {"id": request.env["matjari.family"]._create_family(name)}

    @http.route("/family/v1/invite", type="jsonrpc", auth="user", methods=["POST"])
    def invite(self, family_id, phone):
        return {"id": request.env["matjari.family"]._invite(record_id(family_id), phone)}

    @http.route("/family/v1/respond", type="jsonrpc", auth="user", methods=["POST"])
    def respond(self, membership_id, accept):
        return request.env["matjari.family"]._respond(record_id(membership_id), accept)

    @http.route("/family/v1/remove", type="jsonrpc", auth="user", methods=["POST"])
    def remove(self, membership_id):
        return request.env["matjari.family"]._remove(record_id(membership_id))
