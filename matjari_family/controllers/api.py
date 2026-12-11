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

    @http.route("/family/v1/rename", type="jsonrpc", auth="user", methods=["POST"])
    def rename(self, family_id, name):
        return request.env["matjari.family"]._rename_family(record_id(family_id), name)

    @http.route("/family/v1/suspend", type="jsonrpc", auth="user", methods=["POST"])
    def suspend(self, membership_id, suspended):
        return request.env["matjari.family"]._set_member_suspended(record_id(membership_id), suspended)

    @http.route("/family/v1/archive", type="jsonrpc", auth="user", methods=["POST"])
    def archive(self, family_id):
        return request.env["matjari.family"]._archive_family(record_id(family_id))

    @http.route("/family/v1/relationship", type="jsonrpc", auth="user", methods=["POST"])
    def relationship(self, membership_id, relationship):
        return request.env["matjari.family"]._set_relationship(record_id(membership_id), relationship)

    @http.route("/family/v1/activity", type="jsonrpc", auth="user", methods=["POST"])
    def activity(self, family_id, before_id=None):
        return request.env["matjari.family"]._activity(record_id(family_id), before_id)
