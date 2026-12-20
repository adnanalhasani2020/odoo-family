from odoo import http
from odoo.http import request


class FamilyChat(http.Controller):
    def _service(self):
        return request.env["matjari.family.member"].with_context({})

    @http.route("/family/v1/chat/directory", type="jsonrpc", auth="user", methods=["POST"])
    def directory(self, before_id=None):
        return self._service()._chat_directory(before_id)

    @http.route("/family/v1/chat/messages", type="jsonrpc", auth="user", methods=["POST"])
    def messages(self, membership_id, before_id=None):
        return self._service()._chat_messages(membership_id, before_id)

    @http.route("/family/v1/chat/send", type="jsonrpc", auth="user", methods=["POST"])
    def send(self, membership_id, text, request_key):
        return self._service()._chat_send(membership_id, text, request_key)
