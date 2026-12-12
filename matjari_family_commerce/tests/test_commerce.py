from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import AccessError, ValidationError


@tagged("post_install", "-at_install")
class TestCommerce(TransactionCase):
    def test_policy(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Sponsor", "login": "commerce-sponsor"})
        buyer = users.create({"name": "Buyer", "login": "commerce-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000011", "sms")
        identity._bind(buyer, "+967700000012", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Commerce")
        mid = family.with_user(owner)._invite(fid, "+967700000012")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        p = self.env["product.product"].create({"name": "Allowed"})
        blocked = self.env["product.product"].create({"name": "Blocked"})
        now = fields.Datetime.now()
        service = self.env["matjari.family.grant"].with_user(owner)
        gid = service._configure(mid, scope.id, str(now - timedelta(hours=1)),
            str(now + timedelta(days=1)), 100, "allow", p.ids)
        grant = self.env["matjari.family.grant"].browse(gid)
        summary = service._list_grants(fid)[0]
        self.assertEqual(summary["status"], "active")
        self.assertEqual(summary["remaining"], 100)
        self.assertFalse(summary["checkout_authorized"])
        self.assertEqual(service._policy_history(gid)["rows"][0]["event"], "create")
        with self.assertRaises(AccessError):
            service.with_user(buyer)._policy_history(gid)
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, blocked, 10, "blocked")
        first = grant._reserve(buyer, self.env.company, p, 60, "order-1")
        self.assertEqual(first, grant._reserve(buyer, self.env.company, p, 60, "order-1"))
        with self.assertRaises(ValidationError):
            grant._reserve(buyer, self.env.company, p, 41, "order-2")
        grant._settle("order-1", False)
        grant._reserve(buyer, self.env.company, p, 100, "order-3")
        grant._settle("order-3", True)
        self.assertEqual(grant._used(), 100)
        from ..models.limits import commitment_total
        spend_model = self.env["matjari.family.spend"]
        domain = [("grant_id", "=", grant.id), ("state", "in", ["reserved", "posted"])]
        self.assertEqual(commitment_total(spend_model, domain, grant.currency_id), 100)
        self.assertEqual(commitment_total(spend_model, [("id", "=", 0)], grant.currency_id), 0)
        other_currency = self.env["res.currency"].search([("id", "!=", grant.currency_id.id)], limit=1)
        if other_currency:
            with self.assertRaises(ValidationError):
                commitment_total(spend_model, domain, other_currency)
        self.assertEqual(service._list_grants(fid)[0]["status"], "limit_exhausted")
        grant._record_native_credit("order-3", 25, "account.move:1")
        self.assertEqual(grant._used(), 75)
        grant._record_native_credit("order-3", 25, "account.move:1")
        self.assertEqual(grant._used(), 75)
        with self.assertRaises(ValidationError):
            grant._record_native_credit("order-3", 101, "account.move:2")
        with self.assertRaises(ValidationError):
            grant._record_native_credit("order-3", 20, "account.move:2")
        grant._record_native_credit("order-3", 100, "account.move:3")
        self.assertEqual(grant._used(), 0)
        spend = self.env["matjari.family.spend"].search([
            ("grant_id", "=", grant.id), ("reference", "=", "order-3")])
        self.assertEqual(spend.amount, 100)
        self.assertEqual(spend.refunded_amount, 100)
        today = fields.Date.today().isoformat()
        reports = self.env["matjari.family.spend"]
        report = reports.with_user(owner)._family_report(fid, today, today)
        self.assertEqual(report["currencies"][0]["posted_gross"], 100)
        self.assertEqual(report["currencies"][0]["posted_credit"], 100)
        self.assertEqual(report["currencies"][0]["posted_net"], 0)
        self.assertEqual(report["currencies"][0]["released_amount"], 60)
        self.assertEqual(reports.with_user(buyer)._family_report(fid, today, today)["members"][0]["membership_id"], mid)
        self.assertFalse(reports.with_user(owner)._family_report(fid, today, today, product_id=blocked.id)["rows"])
        family.with_user(owner)._remove(mid)
        self.assertTrue(grant.revoked)
        self.assertEqual(service._list_grants(fid)[0]["status"], "revoked")
        self.assertEqual(service._policy_history(gid)["rows"][0]["event"], "member_removed")
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, p, 1, "order-4")

    def test_shared_budget_across_members(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Budget owner", "login": "budget-owner"})
        one = users.create({"name": "Budget one", "login": "budget-one"})
        two = users.create({"name": "Budget two", "login": "budget-two"})
        identity = self.env["matjari.phone.identity"].sudo()
        for user, number in [(owner, "+967700000031"), (one, "+967700000032"), (two, "+967700000033")]:
            identity._bind(user, number, "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Shared cap")
        mids = []
        for user, number in [(one, "+967700000032"), (two, "+967700000033")]:
            mid = family.with_user(owner)._invite(fid, number)
            family.with_user(user)._respond(mid, True)
            mids.append(mid)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        p = self.env["product.product"].create({"name": "Budget product"})
        now = fields.Datetime.now()
        grant = self.env["matjari.family.grant"]
        grants = [grant.browse(grant.with_user(owner)._configure(
            mid, scope.id, str(now - timedelta(hours=1)), str(now + timedelta(days=1)),
            100, "allow", p.ids)) for mid in mids]
        budget = self.env["matjari.family.budget"]
        budget.with_user(owner)._set_budget(fid, scope.id, 100)
        with self.assertRaises(AccessError):
            budget.with_user(one)._set_budget(fid, scope.id, None)
        budget.with_user(owner)._set_periodic_limits(fid, scope.id, {"daily": 80})
        grant.with_user(owner)._set_periodic_limits(grants[0].id, {"weekly": 70, "monthly": 90})
        with self.assertRaises(AccessError):
            grant.with_user(one)._set_periodic_limits(grants[0].id, {"weekly": None})
        grants[0]._reserve(one, self.env.company, p, 60, "shared-1")
        with self.assertRaises(ValidationError):
            grants[0]._reserve(one, self.env.company, p, 11, "weekly-over")
        with self.assertRaises(ValidationError):
            grants[1]._reserve(two, self.env.company, p, 21, "daily-over")
        self.assertEqual(budget.with_user(owner)._get_budget(fid, scope.id)["periods"]["daily"]["remaining"], 20)
        budget.with_user(owner)._set_periodic_limits(fid, scope.id, {"daily": None})
        with self.assertRaises(ValidationError):
            grants[1]._reserve(two, self.env.company, p, 41, "shared-2")
        grants[1]._reserve(two, self.env.company, p, 40, "shared-3")
        self.assertEqual(budget.with_user(owner)._get_budget(fid, scope.id)["remaining"], 0)

    def test_limit_increase_consent(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Request owner", "login": "request-owner"})
        buyer = users.create({"name": "Request buyer", "login": "request-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000041", "sms")
        identity._bind(buyer, "+967700000042", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Requests")
        mid = family.with_user(owner)._invite(fid, "+967700000042")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        now = fields.Datetime.now()
        grants = self.env["matjari.family.grant"]
        gid = grants.with_user(owner)._configure(mid, scope.id, str(now - timedelta(hours=1)),
            str(now + timedelta(days=2)), 100, "all", [])
        grant = grants.browse(gid)
        requests = self.env["matjari.family.limit.request"]
        row = requests.with_user(buyer)._submit(gid, "total", 150, "Need groceries")
        self.assertEqual(grant.limit_amount, 100)
        with self.assertRaises(AccessError):
            requests.with_user(buyer)._decide(row["id"], True)
        requests.with_user(owner)._decide(row["id"], True)
        self.assertEqual(grant.limit_amount, 150)
        with self.assertRaises(ValidationError):
            requests.with_user(owner)._decide(row["id"], True)
        second = requests.with_user(buyer)._submit(gid, "total", 200)
        grants.with_user(owner)._revoke(gid)
        self.assertEqual(requests.browse(second["id"]).state, "obsolete")

    def test_purchase_limits_and_suspension(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Purchase owner", "login": "purchase-cap-owner"})
        buyer = users.create({"name": "Purchase buyer", "login": "purchase-cap-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000083", "sms")
        identity._bind(buyer, "+967700000084", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Purchase caps")
        mid = family.with_user(owner)._invite(fid, "+967700000084")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        now = fields.Datetime.now()
        service = self.env["matjari.family.grant"]
        gid = service.with_user(owner)._configure(mid, scope.id, str(now - timedelta(hours=1)),
            str(now + timedelta(days=1)), 1000, "all", [])
        grant = service.browse(gid)
        product = self.env["product.product"].create({"name": "Limited product"})
        with self.assertRaises(AccessError):
            service.with_user(buyer)._set_purchase_limits(gid, 50, 1)
        service.with_user(owner)._set_purchase_limits(gid, 50, 1)
        with self.assertRaises(ValidationError):
            grant._reserve(buyer, self.env.company, product, 51, "above-single")
        grant._reserve(buyer, self.env.company, product, 40, "first")
        with self.assertRaises(ValidationError):
            grant._reserve(buyer, self.env.company, product, 1, "above-count")
        grant._settle("first", False)
        grant._reserve(buyer, self.env.company, product, 40, "second")
        grant._settle("second", True)
        family.with_user(owner)._set_member_suspended(mid, True)
        family.with_user(owner)._set_member_suspended(mid, False)
        self.assertTrue(grant.revoked)
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, product, 1, "after-resume")

    def test_category_and_schedule(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Rules owner", "login": "rules-owner"})
        buyer = users.create({"name": "Rules buyer", "login": "rules-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000085", "sms")
        identity._bind(buyer, "+967700000086", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Rules")
        mid = family.with_user(owner)._invite(fid, "+967700000086")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        now = fields.Datetime.now()
        service = self.env["matjari.family.grant"]
        gid = service.with_user(owner)._configure(mid, scope.id, str(now - timedelta(hours=1)),
            str(now + timedelta(days=1)), 1000, "all", [])
        grant = service.browse(gid)
        categories = self.env["product.category"]
        root = categories.create({"name": "Allowed root"})
        child = categories.create({"name": "Allowed child", "parent_id": root.id})
        other = categories.create({"name": "Other group"})
        p = self.env["product.product"].create({"name": "Allowed product", "categ_id": child.id})
        q = self.env["product.product"].create({"name": "Blocked product", "categ_id": other.id})
        with self.assertRaises(AccessError):
            service.with_user(buyer)._set_purchase_rules(gid, None, "all", [])
        with self.assertRaises(ValidationError):
            service.with_user(owner)._set_purchase_rules(gid, {"0": [[600, 300]]}, "all", [])
        service.with_user(owner)._set_purchase_rules(gid, {str(now.weekday()): [[0, 1440]]}, "allow", root.ids)
        grant._check_schedule_and_categories(p, now)
        with self.assertRaises(AccessError):
            grant._check_schedule_and_categories(q, now)
        with self.assertRaises(AccessError):
            grant._check_schedule_and_categories(p, now + timedelta(days=1))
        service.with_user(owner)._set_purchase_rules(gid, None, "deny", root.ids)
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, p, 1, "category-denied")
        grant._reserve(buyer, self.env.company, q, 1, "category-allowed")

    def test_single_use_document_approval(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Approval owner", "login": "approval-owner"})
        buyer = users.create({"name": "Approval buyer", "login": "approval-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000087", "sms")
        identity._bind(buyer, "+967700000088", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Approvals")
        mid = family.with_user(owner)._invite(fid, "+967700000088")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        now = fields.Datetime.now()
        service = self.env["matjari.family.grant"]
        gid = service.with_user(owner)._configure(mid, scope.id, str(now - timedelta(hours=1)),
            str(now + timedelta(days=1)), 100, "all", [])
        grant = service.browse(gid)
        product = self.env["product.product"].create({"name": "Approval product"})
        service.with_user(owner)._set_approval_required(gid, True)
        approvals = self.env["matjari.family.purchase.approval"]
        digest = "a" * 64
        row = approvals.with_user(buyer)._request_document(grant, buyer, product, 25, "sale.order:123", digest)
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, product, 25, "sale.order:123", digest)
        with self.assertRaises(AccessError):
            approvals.with_user(buyer)._decide_purchase(row["id"], True)
        approvals.with_user(owner)._decide_purchase(row["id"], True)
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, product, 26, "sale.order:123", digest)
        with self.assertRaises(AccessError):
            grant._reserve(buyer, self.env.company, product, 25, "sale.order:124", digest)
        grant._reserve(buyer, self.env.company, product, 25, "sale.order:123", digest)
        grant._settle("sale.order:123", True)
        self.assertEqual(approvals.browse(row["id"]).state, "consumed")
        with self.assertRaises(ValidationError):
            grant._reserve(buyer, self.env.company, product, 25, "sale.order:123", digest)
        second = approvals.with_user(buyer)._request_document(grant, buyer, product, 10, "sale.order:125", digest)
        approvals.with_user(owner)._decide_purchase(second["id"], True)
        service.with_user(owner)._set_purchase_limits(gid, 50, 3)
        self.assertEqual(approvals.browse(second["id"]).state, "obsolete")

    def test_single_purchase_grant(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Single owner", "login": "single-owner"})
        buyer = users.create({"name": "Single buyer", "login": "single-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000089", "sms")
        identity._bind(buyer, "+967700000090", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Single purchase")
        mid = family.with_user(owner)._invite(fid, "+967700000090")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        now = fields.Datetime.now()
        service = self.env["matjari.family.grant"]
        gid = service.with_user(owner)._configure(mid, scope.id, str(now - timedelta(hours=1)),
            str(now + timedelta(days=1)), 100, "all", [])
        grant = service.browse(gid)
        product = self.env["product.product"].create({"name": "Single product"})
        service.with_user(owner)._set_single_purchase(gid, True)
        grant._reserve(buyer, self.env.company, product, 20, "single-first")
        with self.assertRaises(ValidationError):
            grant._reserve(buyer, self.env.company, product, 20, "single-second")
        grant._settle("single-first", False)
        grant._reserve(buyer, self.env.company, product, 20, "single-third")
        grant._settle("single-third", True)
        grant._release_cancelled_commitment("single-third")
        with self.assertRaises(ValidationError):
            grant._reserve(buyer, self.env.company, product, 20, "single-fourth")
        with self.assertRaises(AccessError):
            service.with_user(buyer)._set_single_purchase(gid, True, True)
        service.with_user(owner)._set_single_purchase(gid, True, True)
        grant._reserve(buyer, self.env.company, product, 20, "single-fifth")

    def test_permission_alert_deduplication_and_recovery(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Alert owner", "login": "family-alert-owner"})
        buyer = users.create({"name": "Alert buyer", "login": "family-alert-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000095", "sms")
        identity._bind(buyer, "+967700000096", "sms")
        family = self.env["matjari.family"]
        fid = family.with_user(owner)._create_family("Alerts")
        mid = family.with_user(owner)._invite(fid, "+967700000096")
        family.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        product = self.env["product.product"].create({"name": "Alert product"})
        now = fields.Datetime.now()
        service = self.env["matjari.family.grant"]
        grant = service.browse(service.with_user(owner)._configure(
            mid, scope.id, str(now - timedelta(hours=1)), str(now + timedelta(days=1)),
            100, "allow", product.ids))
        service.with_user(owner)._set_periodic_limits(grant.id, {"daily": 100, "weekly": 100, "monthly": 100})
        budgets = self.env["matjari.family.budget"]
        budgets.with_user(owner)._set_budget(fid, scope.id, 100)
        budgets.with_user(owner)._set_periodic_limits(fid, scope.id, {"daily": 100, "weekly": 100, "monthly": 100})
        budget = budgets.search([("family_id", "=", fid), ("scope_id", "=", scope.id)])
        grant._check_family_alerts(now)
        budget._check_budget_alerts(now)
        self.assertFalse(budget.alert_low_cap)
        self.assertEqual(grant.alert_expiring_end, grant.ends_at)
        self.assertFalse(grant.alert_low_cap)
        grant._reserve(buyer, self.env.company, product, 80, "alerts-1")
        grant._settle("alerts-1", True)
        grant._check_family_alerts(now)
        self.assertTrue(grant.alert_low_cap)
        self.assertEqual(set(grant.alert_periods), {"daily", "weekly", "monthly"})
        budget._check_budget_alerts(now)
        self.assertTrue(budget.alert_low_cap)
        self.assertEqual(set(budget.alert_periods), {"daily", "weekly", "monthly"})
        markers = dict(budget.alert_periods)
        budget._check_budget_alerts(now)
        self.assertEqual(budget.alert_periods, markers)
        grant._check_family_alerts(now)
        self.assertEqual(grant.alert_expiring_end, grant.ends_at)
        grant._record_native_credit("alerts-1", 20, "account.move:alert-credit")
        grant._check_family_alerts(now)
        self.assertFalse(grant.alert_low_cap)
        self.assertFalse(grant.alert_periods)
        budget._check_budget_alerts(now)
        self.assertFalse(budget.alert_low_cap)
        self.assertFalse(budget.alert_periods)
        grant._check_family_alerts(now + timedelta(days=2))
        self.assertEqual(grant.alert_expired_end, grant.ends_at)
        self.assertFalse(grant.revoked)
        family.with_user(owner)._remove(mid)
        previous = grant.alert_expired_end
        grant._check_family_alerts(now + timedelta(days=3))
        self.assertEqual(grant.alert_expired_end, previous)

    def test_scoped_catalog_categories_and_barcode(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Catalog owner", "login": "family-catalog-owner"})
        other = users.create({"name": "Catalog other", "login": "family-catalog-other"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000191", "sms")
        identity._bind(other, "+967700000192", "sms")
        families = self.env["matjari.family"]
        fid = families.with_user(owner)._create_family("Catalog")
        other_family = families.with_user(other)._create_family("Other")
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        categories = self.env["product.category"]
        parent = categories.create({"name": "Family catalog root"})
        child = categories.create({"name": "Family catalog child", "parent_id": parent.id})
        empty = categories.create({"name": "Family empty category", "parent_id": parent.id})
        product = self.env["product.product"].create({"name": "Family catalog item",
            "default_code": "FAMILY-CAT-001", "barcode": "999900001919",
            "categ_id": child.id})
        service = self.env["matjari.family.grant"].with_user(owner)
        roots = service._catalog_categories(fid, scope.id)["categories"]
        self.assertIn(parent.id, [r["id"] for r in roots])
        children = service._catalog_categories(fid, scope.id, parent.id)["categories"]
        self.assertEqual([r["id"] for r in children], [child.id])
        result = service._catalog(fid, scope.id, "999900001919", category_id=parent.id)["products"]
        self.assertEqual([r["id"] for r in result], [product.id])
        self.assertEqual(result[0]["unit_id"], product.uom_id.id)
        self.assertEqual(result[0]["category_id"], child.id)
        self.assertFalse(service._catalog(fid, scope.id, category_id=empty.id)["products"])
        self.assertEqual(service._catalog(fid, scope.id, "FAMILY-CAT-001")["products"][0]["id"], product.id)
        with self.assertRaises(AccessError):
            service.with_user(other)._catalog_categories(other_family, scope.id)
        with self.assertRaises(AccessError):
            service.with_user(other)._catalog(fid, scope.id)
        families.with_user(owner)._archive_family(fid)
        with self.assertRaises(AccessError):
            service._catalog(fid, scope.id)

    def test_archived_family_has_no_new_commerce_scopes(self):
        users = self.env["res.users"]
        owner = users.create({"name": "Archive owner", "login": "commerce-archive-owner"})
        buyer = users.create({"name": "Archive buyer", "login": "commerce-archive-buyer"})
        identity = self.env["matjari.phone.identity"].sudo()
        identity._bind(owner, "+967700000061", "sms")
        identity._bind(buyer, "+967700000062", "sms")
        families = self.env["matjari.family"]
        fid = families.with_user(owner)._create_family("Archive test")
        mid = families.with_user(owner)._invite(fid, "+967700000062")
        families.with_user(buyer)._respond(mid, True)
        scope = self.env["matjari.family.merchant.scope"].create({
            "company_id": self.env.company.id, "sponsor_id": owner.id, "approved": True})
        grants = self.env["matjari.family.grant"].with_user(owner)
        self.assertTrue(grants._scopes(fid))
        families.with_user(owner)._archive_family(fid)
        self.assertFalse(grants._scopes(fid))
        with self.assertRaises(AccessError):
            grants._catalog_scope(fid, scope.id)
