from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestFamilyHttpAPI(HttpCase):
    def test_authenticated_membership_and_cross_family_denial(self):
        users = self.env["res.users"]
        identity = self.env["matjari.phone.identity"].sudo()
        password = "family-http-test-password"
        numbers = ["+967700000181", "+967700000182", "+967700000183"]
        for i, number in enumerate(numbers):
            user = users.create({"name": "HTTP family %s" % i,
                                 "login": "family-http-%s" % i, "password": password,
                                 "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
            identity._bind(user, number, "sms")

        def rpc(path, **params):
            response = self.url_open("/family/v1/" + path, json=self.build_rpc_payload(params))
            return response.json()

        # Authentication is enforced by the route, not just the model.
        self.assertIn("error", rpc("list"))
        self.authenticate(numbers[0], password)
        fid = rpc("create", name="HTTP family")["result"]["id"]
        self.assertIn("error", rpc("invite", family_id=True, phone=numbers[1]))
        mid = rpc("invite", family_id=fid, phone=numbers[1])["result"]["id"]
        self.assertIn("error", rpc("respond", membership_id=mid, accept=True))

        self.authenticate(numbers[2], password)
        self.assertIn("error", rpc("activity", family_id=fid))
        self.assertIn("error", rpc("rename", family_id=fid, name="Unauthorized"))
        self.assertIn("error", rpc("respond", membership_id=mid, accept=True))
        self.assertFalse(rpc("list")["result"]["memberships"])

        self.authenticate(numbers[1], password)
        self.assertIn("result", rpc("respond", membership_id=mid, accept=True))
        self.assertEqual(rpc("list")["result"]["memberships"][0]["state"], "active")
        self.assertIn("error", rpc("suspend", membership_id=mid, suspended=True))
        self.authenticate(numbers[0], password)
        self.assertEqual(rpc("list")["result"]["owned"][0]["members"][0]["state"], "active")
        self.assertIn("result", rpc("remove", membership_id=mid))
        self.authenticate(numbers[1], password)
        self.assertFalse(rpc("list")["result"]["memberships"])
