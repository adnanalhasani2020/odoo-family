import math

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import float_compare

from .limits import period_domain, period_values, period_summary, check_periods, commitment_total


def amount_value(value, currency):
    if type(value) not in (int, float) or not 0 < value <= 1e12 or not math.isfinite(value):
        raise ValidationError(_("Invalid amount."))
    amount = currency.round(value)
    if amount <= 0:
        raise ValidationError(_("Amount must be positive."))
    return amount


class MerchantScope(models.Model):
    _name = "matjari.family.merchant.scope"
    _description = "Merchant approval for family delegation"
    _rec_name = "company_id"

    company_id = fields.Many2one("res.company", required=True, ondelete="restrict", index=True)
    sponsor_id = fields.Many2one("res.users", required=True, ondelete="restrict", index=True)
    partner_id = fields.Many2one("res.partner", related="sponsor_id.partner_id", readonly=True)
    approved = fields.Boolean(default=False)
    _unique_scope = models.Constraint("UNIQUE(company_id, sponsor_id)", "Merchant scope already exists.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("company_id") not in self.env.companies.ids:
                raise AccessError(_("Company not available."))
            if not self.env["matjari.phone.identity"].sudo().search_count([
                ("user_id", "=", vals.get("sponsor_id")), ("user_id.active", "=", True)]):
                raise ValidationError(_("Verified sponsor required."))
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) - {"approved"}:
            raise ValidationError(_("Scope identity cannot be changed."))
        return super().write(vals)

    def _lock(self):
        self.ensure_one()
        self.env.cr.execute("SELECT id FROM matjari_family_merchant_scope WHERE id = %s FOR UPDATE", [self.id])
        self.invalidate_recordset()


class FamilyGrant(models.Model):
    _name = "matjari.family.grant"
    _description = "Family purchase permission"
    _order = "id desc"

    member_id = fields.Many2one("matjari.family.member", required=True, ondelete="restrict", index=True)
    scope_id = fields.Many2one("matjari.family.merchant.scope", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one("res.company", related="scope_id.company_id", store=True)
    currency_id = fields.Many2one("res.currency", required=True, ondelete="restrict")
    starts_at = fields.Datetime(required=True)
    ends_at = fields.Datetime(required=True)
    limit_amount = fields.Monetary(required=True)
    per_purchase_limit = fields.Monetary(default=0)
    daily_purchase_count = fields.Integer(default=0)
    daily_limit = fields.Monetary(default=0)
    weekly_limit = fields.Monetary(default=0)
    monthly_limit = fields.Monetary(default=0)
    mode = fields.Selection([("all", "All"), ("allow", "Only selected"), ("deny", "Except selected")], required=True)
    product_ids = fields.Many2many("product.product", string="Selected products")
    require_purchase_approval = fields.Boolean(default=False)
    single_purchase_only = fields.Boolean(default=False)
    single_purchase_consumed = fields.Boolean(default=False, readonly=True, copy=False)
    schedule = fields.Json(default=dict)
    category_mode = fields.Selection([("all", "All categories"), ("allow", "Only categories"),
        ("deny", "Except categories")], default="all", required=True)
    category_ids = fields.Many2many("product.category", string="Selected categories")
    revoked = fields.Boolean(default=False)
    _unique_grant = models.Constraint("UNIQUE(member_id, scope_id)", "Permission already exists.")

    @api.model
    def _products(self, company, ids):
        if not isinstance(ids, list) or len(ids) > 1000 or any(type(i) is not int or i <= 0 for i in ids):
            raise ValidationError(_("Invalid products."))
        products = self.env["product.product"].sudo().search([
            ("id", "in", ids), ("active", "=", True), ("sale_ok", "=", True),
            "|", ("company_id", "=", False), ("company_id", "=", company.id)])
        if set(products.ids) != set(ids):
            raise ValidationError(_("Product not available."))
        return products

    def _used(self, period=None, now=None):
        self.ensure_one()
        domain = [("grant_id", "=", self.id), ("state", "in", ["reserved", "posted"])]
        domain += period_domain(period, now or self.env.cr.now())
        return commitment_total(self.env["matjari.family.spend"], domain, self.currency_id)

    @api.model
    def _set_periodic_limits(self, grant_id, limits):
        actor = self.env["matjari.family"]._actor()
        grant = self.sudo().search([("id", "=", grant_id),
            ("member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Permission not available."))
        grant.member_id.family_id._lock()
        grant.invalidate_recordset()
        vals = period_values(grant, limits, amount_value)
        grant._log(actor, "periodic_limits", vals)
        grant.write(vals)
        return period_summary(grant)

    @api.model
    def _set_single_purchase(self, grant_id, enabled, rearm=False):
        actor = self.env["matjari.family"]._actor()
        if type(enabled) is not bool or type(rearm) is not bool or (rearm and not enabled):
            raise ValidationError(_("Invalid single-purchase policy."))
        grant = self.sudo().search([("id", "=", grant_id),
            ("member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Permission unavailable."))
        grant.member_id.family_id._lock()
        grant.invalidate_recordset()
        if grant.revoked or grant.member_id.state != "active" or grant.member_id.family_id.archived:
            raise ValidationError(_("Active permission required."))
        if self.env["matjari.family.spend"].sudo().search_count([
                ("grant_id", "=", grant.id), ("state", "=", "reserved")], limit=1):
            raise ValidationError(_("Resolve pending purchases before changing single-purchase policy."))
        if grant.single_purchase_only != enabled or rearm:
            vals = {"single_purchase_only": enabled}
            if rearm or (enabled and not grant.single_purchase_only):
                vals["single_purchase_consumed"] = False
            grant._log(actor, "single_purchase_policy", vals)
            grant.write(vals)
        return grant._single_purchase_summary()

    def _single_purchase_summary(self):
        self.ensure_one()
        pending = bool(self.env["matjari.family.spend"].sudo().search_count([
            ("grant_id", "=", self.id), ("state", "=", "reserved")], limit=1))
        return {"enabled": self.single_purchase_only, "consumed": self.single_purchase_consumed,
                "available": not self.single_purchase_only or (not self.single_purchase_consumed and not pending)}

    @api.model
    def _set_approval_required(self, grant_id, required):
        actor = self.env["matjari.family"]._actor()
        if type(required) is not bool:
            raise ValidationError(_("Expected a boolean."))
        grant = self.sudo().search([("id", "=", grant_id),
            ("member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Permission unavailable."))
        grant.member_id.family_id._lock()
        grant.invalidate_recordset()
        if grant.revoked or grant.member_id.state != "active" or grant.member_id.family_id.archived:
            raise ValidationError(_("Active permission required."))
        if grant.require_purchase_approval != required:
            grant._log(actor, "purchase_approval_policy", {"require_purchase_approval": required})
            grant.write({"require_purchase_approval": required})
        return True

    @api.model
    def _set_purchase_rules(self, grant_id, schedule, category_mode, category_ids):
        actor = self.env["matjari.family"]._actor()
        grant = self.sudo().search([("id", "=", grant_id),
            ("member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Permission not available."))
        grant.member_id.family_id._lock()
        grant.invalidate_recordset()
        if grant.member_id.family_id.archived or grant.revoked or grant.member_id.state != "active":
            raise ValidationError(_("Active permission required."))
        # A null schedule disables the restriction. Empty map is not a valid schedule.
        if schedule is not None:
            if not isinstance(schedule, dict) or not schedule or set(schedule) - set("0123456"):
                raise ValidationError(_("Invalid UTC purchase schedule."))
            for windows in schedule.values():
                if not isinstance(windows, list) or not 1 <= len(windows) <= 8:
                    raise ValidationError(_("Invalid purchase hours."))
                last = -1
                for window in windows:
                    if (not isinstance(window, list) or len(window) != 2
                            or any(type(v) is not int for v in window)
                            or not 0 <= window[0] < window[1] <= 1440 or window[0] < last):
                        raise ValidationError(_("Use ordered nonoverlapping minute intervals."))
                    last = window[1]
        if (category_mode not in ("all", "allow", "deny") or not isinstance(category_ids, list)
                or len(category_ids) > 200 or any(type(v) is not int or not 0 < v <= 2147483647 for v in category_ids)):
            raise ValidationError(_("Invalid category rule."))
        if (category_mode == "all" and category_ids) or (category_mode in ("allow", "deny") and not category_ids):
            raise ValidationError(_("Select categories matching the chosen rule."))
        categories = self.env["product.category"].sudo().browse(category_ids).exists()
        if set(categories.ids) != set(category_ids):
            raise ValidationError(_("Category not available."))
        # Restrict selectable categories to those represented in the merchant catalog
        # (including their ancestors), so an unrelated category ID cannot be probed.
        for category in categories:
            if not self.env["product.product"].sudo().search_count([
                ("active", "=", True), ("sale_ok", "=", True),
                ("company_id", "in", [False, grant.company_id.id]),
                ("categ_id", "child_of", category.id)], limit=1):
                raise ValidationError(_("Category not available."))
        vals = {"schedule": schedule or {}, "category_mode": category_mode,
                "category_ids": [(6, 0, categories.ids)]}
        grant._log(actor, "purchase_rules", vals)
        grant.write(vals)
        return grant._purchase_rules_summary()

    def _purchase_rules_summary(self):
        self.ensure_one()
        return {"schedule": self.schedule or None, "timezone": "UTC",
                "category_mode": self.category_mode, "category_ids": self.category_ids.ids}

    def _check_schedule_and_categories(self, products, now):
        self.ensure_one()
        if self.schedule:
            minute = now.hour * 60 + now.minute
            if not any(start <= minute < end for start, end in self.schedule.get(str(now.weekday()), [])):
                raise AccessError(_("Purchase outside permitted hours."))
        if self.category_mode != "all":
            categories = self.env["product.category"].sudo().search([
                ("id", "child_of", self.category_ids.ids)])
            selected = set(products.categ_id.ids)
            allowed = set(categories.ids)
            if ((self.category_mode == "allow" and not selected <= allowed)
                    or (self.category_mode == "deny" and selected & allowed)):
                raise AccessError(_("Product category not permitted."))

    @api.model
    def _set_purchase_limits(self, grant_id, per_purchase, daily_count):
        actor = self.env["matjari.family"]._actor()
        grant = self.sudo().search([("id", "=", grant_id),
            ("member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Permission not available."))
        grant.member_id.family_id._lock()
        grant.invalidate_recordset()
        if grant.member_id.family_id.archived or grant.revoked or grant.member_id.state != "active":
            raise ValidationError(_("Active permission required."))
        if daily_count is not None and (type(daily_count) is not int or not 1 <= daily_count <= 1000):
            raise ValidationError(_("Invalid daily purchase count."))
        vals = {"per_purchase_limit": 0 if per_purchase is None else amount_value(per_purchase, grant.currency_id),
                "daily_purchase_count": daily_count or 0}
        grant._log(actor, "purchase_limits", vals)
        grant.write(vals)
        return grant._purchase_limits_summary()

    def _purchase_limits_summary(self):
        self.ensure_one()
        count = self.env["matjari.family.spend"].sudo().search_count([
            ("grant_id", "=", self.id), ("state", "in", ["reserved", "posted"])]
            + period_domain("daily", self.env.cr.now()))
        return {"per_purchase_limit": self.per_purchase_limit or None,
                "daily_purchase_count": self.daily_purchase_count or None,
                "daily_used_count": count,
                "daily_remaining_count": max(0, self.daily_purchase_count - count) if self.daily_purchase_count else None}

    def _check_purchase_limits(self, amount):
        self.ensure_one()
        if self.single_purchase_only and not self._single_purchase_summary()["available"]:
            raise ValidationError(_("Single-purchase permission already used or reserved."))
        if self.per_purchase_limit and float_compare(amount, self.per_purchase_limit,
                precision_rounding=self.currency_id.rounding) > 0:
            raise ValidationError(_("Per-purchase limit exceeded."))
        if self.daily_purchase_count and self._purchase_limits_summary()["daily_remaining_count"] == 0:
            raise ValidationError(_("Daily purchase count exceeded."))

    @api.model
    def _scopes(self, family_id):
        family = self.env["matjari.family"]._owned(family_id)
        if family.archived:
            return []
        scopes = self.env["matjari.family.merchant.scope"].sudo().with_context({}).search([
            ("sponsor_id", "=", family.owner_id.id), ("approved", "=", True),
            ("company_id.active", "=", True)])
        return [{"id": s.id, "merchant": s.company_id.name, "currency": s.company_id.currency_id.name} for s in scopes]

    @api.model
    def _catalog_scope(self, family_id, scope_id):
        family = self.env["matjari.family"]._owned(family_id)
        if family.archived:
            raise AccessError(_("Archived family."))
        scope = self.env["matjari.family.merchant.scope"].sudo().with_context({}).search([
            ("id", "=", scope_id), ("sponsor_id", "=", family.owner_id.id), ("approved", "=", True),
            ("company_id.active", "=", True)], limit=1)
        if not scope:
            raise AccessError(_("Merchant not available."))
        return scope

    @api.model
    def _catalog_domain(self, scope):
        return [("active", "=", True), ("sale_ok", "=", True),
                ("company_id", "in", [False, scope.company_id.id])]

    @api.model
    def _catalog(self, family_id, scope_id, query="", offset=0, category_id=None):
        scope = self._catalog_scope(family_id, scope_id)
        if not isinstance(query, str) or len(query) > 100 or type(offset) is not int or not 0 <= offset <= 100000:
            raise ValidationError(_("Invalid search."))
        if category_id is not None and (type(category_id) is not int or not 0 < category_id <= 2147483647):
            raise ValidationError(_("Invalid category."))
        domain = self._catalog_domain(scope)
        if category_id is not None:
            domain.append(("categ_id", "child_of", category_id))
        query = query.strip()
        if query:
            domain += ["|", "|", ("name", "ilike", query), ("default_code", "ilike", query),
                       ("barcode", "=", query)]
        products = self.env["product.product"].sudo().with_context(
            allowed_company_ids=[scope.company_id.id], lang=self.env.user.lang or "en_US").with_company(
            scope.company_id).search(domain, limit=51, offset=offset, order="id")
        return {"products": [{"id": p.id, "name": p.display_name, "code": p.default_code or None,
                    "barcode": p.barcode or None, "category_id": p.categ_id.id,
                    "category": p.categ_id.display_name, "unit_id": p.uom_id.id,
                    "unit": p.uom_id.display_name} for p in products[:50]],
                "next_offset": offset + 50 if len(products) > 50 else None}

    @api.model
    def _catalog_categories(self, family_id, scope_id, parent_id=None, after_id=0):
        scope = self._catalog_scope(family_id, scope_id)
        if (parent_id is not None and (type(parent_id) is not int or not 0 < parent_id <= 2147483647)
                or type(after_id) is not int or not 0 <= after_id <= 2147483647):
            raise ValidationError(_("Invalid category cursor."))
        # Native category tree only; never expose unrelated merchant categories.
        categories = self.env["product.category"].sudo().with_context(lang=self.env.user.lang or "en_US")
        products = self.env["product.product"].sudo().with_context(
            allowed_company_ids=[scope.company_id.id]).with_company(scope.company_id)
        domain = self._catalog_domain(scope)
        rows = []
        cursor = after_id
        while len(rows) < 51:
            batch = categories.search([("parent_id", "=", parent_id or False), ("id", ">", cursor)],
                                      order="id", limit=100)
            if not batch:
                break
            for category in batch:
                if products.search_count(domain + [("categ_id", "child_of", category.id)], limit=1):
                    rows.append({"id": category.id, "name": category.name,
                                 "parent_id": category.parent_id.id or None})
                    if len(rows) == 51:
                        break
            cursor = batch[-1].id
            if len(batch) < 100:
                break
        return {"categories": rows[:50], "next_after_id": rows[49]["id"] if len(rows) > 50 else None}

    @api.model
    def _configure(self, membership_id, scope_id, starts_at, ends_at, limit, mode, product_ids):
        family_service = self.env["matjari.family"]
        actor = family_service._actor()
        member = self.env["matjari.family.member"].sudo().search([
            ("id", "=", membership_id), ("family_id.owner_id", "=", actor.id)], limit=1)
        if not member:
            raise AccessError(_("Membership not available."))
        family = member.family_id
        family._lock()
        member.invalidate_recordset()
        if family.archived or member.state != "active":
            raise ValidationError(_("Active membership required."))
        scope = self.env["matjari.family.merchant.scope"].sudo().search([
            ("id", "=", scope_id), ("sponsor_id", "=", actor.id)], limit=1)
        if not scope:
            raise AccessError(_("Merchant not available."))
        scope._lock()
        if not scope.approved or not scope.company_id.active:
            raise AccessError(_("Active merchant approval required."))
        if mode not in ("all", "allow", "deny"):
            raise ValidationError(_("Invalid product rule."))
        products = self._products(scope.company_id, product_ids)
        if mode == "all" and products:
            raise ValidationError(_("All mode cannot include selected products."))
        if mode == "allow" and not products:
            raise ValidationError(_("Select at least one product."))
        try:
            start, end = fields.Datetime.to_datetime(starts_at), fields.Datetime.to_datetime(ends_at)
        except (TypeError, ValueError, OverflowError):
            raise ValidationError(_("Invalid UTC dates."))
        if not start or not end or start >= end or end <= fields.Datetime.now():
            raise ValidationError(_("Invalid validity period."))
        currency = scope.company_id.currency_id
        cap = amount_value(limit, currency)
        grant = self.sudo().search([("member_id", "=", member.id), ("scope_id", "=", scope.id)], limit=1)
        if grant and (grant.currency_id != currency or float_compare(cap, grant._used(), precision_rounding=currency.rounding) < 0):
            raise ValidationError(_("Limit cannot be below used funds; currency must remain unchanged."))
        values = {"starts_at": start, "ends_at": end, "limit_amount": cap, "mode": mode,
                  "product_ids": [(6, 0, products.ids)], "revoked": False}
        if grant:
            grant._log(actor, "update", values)
            grant.write(values)
        else:
            grant = self.sudo().create(dict(values, member_id=member.id, scope_id=scope.id, currency_id=currency.id))
            grant._log(actor, "create", values)
        family._notify_users(member.user_id, _("Your family purchase permission has changed."))
        return grant.id

    def _log(self, actor, event, values=None):
        self.ensure_one()
        import json
        self.env["matjari.family.grant.audit"].sudo().create({
            "grant_id": self.id, "actor_id": actor.id, "event": event,
            "details": json.dumps({"before": {"limit": self.limit_amount, "mode": self.mode,
                "products": self.product_ids.ids, "start": str(self.starts_at), "end": str(self.ends_at),
                "revoked": self.revoked, "daily_limit": self.daily_limit,
                "weekly_limit": self.weekly_limit, "monthly_limit": self.monthly_limit,
                "per_purchase_limit": self.per_purchase_limit, "daily_purchase_count": self.daily_purchase_count,
                "purchase_rules": self._purchase_rules_summary()}, "change": values or {}}, default=str),
        })

    @api.model
    def _revoke(self, grant_id):
        actor = self.env["matjari.family"]._actor()
        grant = self.sudo().search([("id", "=", grant_id), ("member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Permission not available."))
        grant.member_id.family_id._lock()
        grant.invalidate_recordset()
        if not grant.revoked:
            grant._log(actor, "revoke")
            grant.write({"revoked": True})
            grant.member_id.family_id._notify_users(grant.member_id.user_id, _("Your family purchase permission was revoked."))
        return True

    @api.model
    def _list_grants(self, family_id):
        actor = self.env["matjari.family"]._actor()
        family = self.env["matjari.family"].sudo().browse(family_id).exists()
        if not family:
            raise AccessError(_("Family not available."))
        domain = [("member_id.family_id", "=", family.id)]
        if family.owner_id.id != actor.id:
            domain += [("member_id.user_id", "=", actor.id), ("member_id.state", "=", "active")]
            if not self.env["matjari.family.member"].sudo().search_count([
                ("family_id", "=", family.id), ("user_id", "=", actor.id), ("state", "=", "active")]):
                raise AccessError(_("Family not available."))
        now = fields.Datetime.now()
        return [g._mobile_summary(now) for g in self.sudo().search(domain)]

    def _mobile_summary(self, now):
        self.ensure_one()
        g = self
        used = g._used()
        remaining = g.currency_id.round(max(0, g.limit_amount - used))
        single = g._single_purchase_summary()
        member = g.member_id
        owner = member.family_id.owner_id
        identities = self.env["matjari.phone.identity"].sudo()
        if g.revoked or member.family_id.archived or member.state != "active":
            status = "revoked"
        elif not g.company_id.active:
            status = "merchant_unavailable"
        elif not g.scope_id.approved:
            status = "merchant_unapproved"
        elif (not owner.active or not member.user_id.active or
              identities.search_count([("user_id", "in", (owner | member.user_id).ids)]) != 2):
            status = "account_unavailable"
        elif g.currency_id != g.company_id.currency_id:
            status = "currency_changed"
        elif now >= g.ends_at:
            status = "expired"
        elif now < g.starts_at:
            status = "not_started"
        elif not single["available"]:
            status = "single_purchase_unavailable"
        elif not remaining:
            status = "limit_exhausted"
        else:
            status = "active"
        # Display status only, never an authorization for a particular basket.
        return {"id": g.id, "membership_id": member.id, "merchant": g.company_id.name,
                 "scope_id": g.scope_id.id, "company_id": g.company_id.id,
                 "currency": g.currency_id.name, "limit": g.limit_amount, "used": used,
                 "remaining": remaining, "status": status, "checkout_authorized": False,
                 "periods": period_summary(g), "period_timezone": "UTC",
                 "purchase_limits": g._purchase_limits_summary(), "purchase_rules": g._purchase_rules_summary(), "require_purchase_approval": g.require_purchase_approval,
                 "single_purchase": single,
                 "starts_at": str(g.starts_at), "ends_at": str(g.ends_at), "mode": g.mode,
                 "products": g.product_ids.ids, "revoked": g.revoked, "merchant_approved": g.scope_id.approved}

    @api.model
    def _policy_history(self, grant_id, before_id=None):
        actor = self.env["matjari.family"]._actor()
        grant = self.sudo().search([("id", "=", grant_id),
            ("member_id.family_id.owner_id", "=", actor.id)], limit=1)
        if not grant:
            raise AccessError(_("Permission not available."))
        if before_id is not None and (type(before_id) is not int or not 0 < before_id <= 2147483647):
            raise ValidationError(_("Invalid activity cursor."))
        domain = [("grant_id", "=", grant.id)]
        if before_id is not None:
            domain.append(("id", "<", before_id))
        rows = self.env["matjari.family.grant.audit"].sudo().search(domain, order="id desc", limit=51)
        import json
        result = []
        for row in rows[:50]:
            try:
                details = json.loads(row.details or "{}")
            except (TypeError, ValueError):
                details = {}
            result.append({"id": row.id, "event": row.event,
                           "actor": row.actor_id.name, "created_at": str(row.create_date),
                           "details": details if isinstance(details, dict) else {}})
        return {"rows": result, "next_before_id": rows[49].id if len(rows) > 50 else None}

    @api.model
    def _history(self, grant_id, before_id=None):
        actor = self.env["matjari.family"]._actor()
        grant = self.sudo().browse(grant_id).exists()
        if not grant or (grant.member_id.family_id.owner_id.id != actor.id and
                         grant.member_id.user_id.id != actor.id):
            raise AccessError(_("Permission not available."))
        domain = [("grant_id", "=", grant.id)]
        if before_id:
            domain.append(("id", "<", before_id))
        rows = self.env["matjari.family.spend"].sudo().search(domain, limit=51, order="id desc")
        return {"rows": [{"id": r.id, "reference": r.reference, "amount": r.amount,
                          "currency": r.currency_id.name, "state": r.state,
                          "refunded_amount": r.refunded_amount,
                          "net_amount": r.currency_id.round(r.amount - r.refunded_amount),
                          "created_at": str(r.create_date), "settled_at": str(r.settled_at or ""),
                          "released_at": str(r.released_at or ""),
                          "products": [{"id": p.id, "name": p.display_name} for p in r.product_ids]}
                         for r in rows[:50]],
                "next_before_id": rows[49].id if len(rows) > 50 else None}

    def _reserve(self, buyer, company, products, total, reference, approval_digest=None):
        """Trusted checkout adapter only. Never call with client-supplied totals."""
        self.ensure_one()
        if not isinstance(reference, str) or not 1 <= len(reference) <= 180:
            raise ValidationError(_("Invalid checkout reference."))
        grant = self.sudo()
        member = grant.member_id
        member.family_id._lock()
        member.invalidate_recordset()
        grant.invalidate_recordset()
        scope = grant.scope_id
        scope._lock()
        selected = grant._check_purchase_policy(buyer, company, products)
        amount = amount_value(total, grant.currency_id)
        spend = grant.env["matjari.family.spend"].sudo()
        existing = spend.search([("grant_id", "=", grant.id), ("reference", "=", reference)], limit=1)
        if existing:
            if existing.state == "reserved" and existing.amount == amount and set(existing.product_ids.ids) == selected:
                return existing
            raise ValidationError(_("Checkout reference already used."))
        if float_compare(grant._used() + amount, grant.limit_amount, precision_rounding=grant.currency_id.rounding) > 0:
            raise ValidationError(_("Spending limit exceeded."))
        grant._check_purchase_limits(amount)
        grant._check_periodic_caps(amount)
        grant._check_shared_cap(amount)
        grant.env["matjari.family.purchase.approval"]._consume_document(grant, reference, approval_digest, amount, selected)
        return spend.create({"grant_id": grant.id, "reference": reference, "amount": amount,
                             "product_ids": [(6, 0, list(selected))]})

    def _check_purchase_policy(self, buyer, company, products):
        """Shared non-mutating policy check; checkout must hold existing locks."""
        self.ensure_one()
        grant = self.sudo()
        member = grant.member_id
        scope = grant.scope_id
        if buyer.id != member.user_id.id or company.id != scope.company_id.id:
            raise AccessError(_("Wrong buyer or merchant."))
        if not buyer.active or not member.family_id.owner_id.active or not grant.env["matjari.phone.identity"].sudo().search_count([("user_id", "=", buyer.id)]) or not grant.env["matjari.phone.identity"].sudo().search_count([("user_id", "=", member.family_id.owner_id.id)]):
            raise AccessError(_("Verified active accounts required."))
        if not scope.company_id.active:
            raise AccessError(_("Merchant unavailable."))
        if grant.currency_id != company.currency_id:
            raise ValidationError(_("Merchant currency changed."))
        selected = set(grant._products(company, products.ids).ids)
        if not selected:
            raise ValidationError(_("Empty purchase."))
        now = fields.Datetime.now()
        if grant.revoked or member.family_id.archived or member.state != "active" or not scope.approved or not grant.starts_at <= now < grant.ends_at:
            raise AccessError(_("Purchase permission unavailable."))
        allowed = set(grant.product_ids.ids)
        if (grant.mode == "allow" and not selected <= allowed) or (grant.mode == "deny" and selected & allowed):
            raise AccessError(_("Product not permitted."))
        grant._check_schedule_and_categories(products, now)
        return selected

    def _check_periodic_caps(self, amount):
        self.ensure_one()
        check_periods(self, amount)

    def _check_shared_cap(self, amount):
        self.ensure_one()
        budget = self.env["matjari.family.budget"].sudo().search([
            ("family_id", "=", self.member_id.family_id.id), ("scope_id", "=", self.scope_id.id)],
            limit=1)
        if budget and budget.enabled:
            if budget.currency_id != self.currency_id:
                raise ValidationError(_("Shared budget currency mismatch."))
            if float_compare(budget._used() + amount, budget.limit_amount,
                             precision_rounding=budget.currency_id.rounding) > 0:
                raise ValidationError(_("Shared family spending limit exceeded."))
            check_periods(budget, amount)

    def _record_native_credit(self, reference, cumulative_amount, document_reference):
        """Trusted adapter sets the proven cumulative native credit total."""
        self.ensure_one()
        grant = self.sudo()
        grant.member_id.family_id._lock()
        spend = grant.env["matjari.family.spend"].sudo().search([
            ("grant_id", "=", grant.id), ("reference", "=", reference)], limit=1)
        if not spend or spend.state != "posted":
            raise ValidationError(_("Committed purchase required."))
        amount = amount_value(cumulative_amount, grant.currency_id)
        rounding = grant.currency_id.rounding
        if (float_compare(amount, spend.amount, precision_rounding=rounding) > 0
                or float_compare(amount, spend.refunded_amount, precision_rounding=rounding) < 0):
            raise ValidationError(_("Invalid cumulative credit."))
        if amount != spend.refunded_amount:
            spend.write({"refunded_amount": amount})
            grant._log(self.env.user, "native_credit",
                       {"reference": reference, "document": document_reference, "credited_total": amount})
            grant.member_id.family_id._notify_users(grant.member_id.user_id | grant.member_id.family_id.owner_id,
                _("A credit was applied to a family purchase."))
        return spend

    def _release_cancelled_commitment(self, reference):
        """Private adapter hook, only after a native cancellation is proven."""
        self.ensure_one()
        grant = self.sudo()
        grant.member_id.family_id._lock()
        spend = grant.env["matjari.family.spend"].sudo().search([
            ("grant_id", "=", grant.id), ("reference", "=", reference)], limit=1)
        if not spend:
            raise ValidationError(_("Purchase commitment not found."))
        if spend.state == "released":
            return True
        if spend.state != "posted":
            raise ValidationError(_("Only committed purchases can be released here."))
        spend.write({"state": "released", "released_at": fields.Datetime.now(),
                     "release_actor_id": self.env.uid})
        grant._log(self.env.user, "cancel_commitment",
                   {"reference": reference, "amount": spend.amount})
        grant.member_id.family_id._notify_users(grant.member_id.user_id | grant.member_id.family_id.owner_id,
            _("A family purchase was cancelled."))
        return True

    def _settle(self, reference, posted):
        """Trusted adapter settles an existing reservation, not a new purchase."""
        self.ensure_one()
        if type(posted) is not bool:
            raise ValidationError(_("Invalid settlement."))
        grant = self.sudo()
        grant.member_id.family_id._lock()
        spend = grant.env["matjari.family.spend"].sudo().search([
            ("grant_id", "=", grant.id), ("reference", "=", reference)], limit=1)
        if not spend:
            raise ValidationError(_("Reservation not found."))
        target = "posted" if posted else "released"
        if spend.state == target:
            return True
        if spend.state != "reserved":
            raise ValidationError(_("Reservation already settled."))
        spend.write({"state": target, "settled_at": fields.Datetime.now()})
        if posted and grant.single_purchase_only:
            grant.write({"single_purchase_consumed": True})
            grant._log(self.env.user, "single_purchase_consumed", {"reference": reference})
        if posted:
            grant.member_id.family_id._notify_users(grant.member_id.user_id | grant.member_id.family_id.owner_id,
                _("A family purchase has been committed."))
        return True


class FamilySpend(models.Model):
    _name = "matjari.family.spend"
    _description = "Family purchase reservation"
    _order = "id desc"

    grant_id = fields.Many2one("matjari.family.grant", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one("res.company", related="grant_id.company_id", store=True)
    currency_id = fields.Many2one("res.currency", related="grant_id.currency_id", store=True)
    reference = fields.Char(required=True)
    amount = fields.Monetary(required=True)
    refunded_amount = fields.Monetary(default=0, readonly=True, copy=False)
    _refund_bounds = models.Constraint("CHECK(refunded_amount >= 0 AND refunded_amount <= amount)", "Invalid credited amount.")
    product_ids = fields.Many2many("product.product")
    state = fields.Selection([("reserved", "Reserved"), ("posted", "Posted"), ("released", "Released")], default="reserved", required=True)
    settled_at = fields.Datetime()
    released_at = fields.Datetime(readonly=True)
    release_actor_id = fields.Many2one("res.users", readonly=True, ondelete="restrict")
    _unique_reference = models.Constraint("UNIQUE(grant_id, reference)", "Checkout reference already used.")


class GrantAudit(models.Model):
    _name = "matjari.family.grant.audit"
    _description = "Purchase permission audit"
    _order = "id desc"

    grant_id = fields.Many2one("matjari.family.grant", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one("res.company", related="grant_id.company_id", store=True)
    actor_id = fields.Many2one("res.users", required=True, ondelete="restrict")
    event = fields.Char(required=True)
    details = fields.Text()


class Member(models.Model):
    _inherit = "matjari.family.member"

    def _before_family_removal(self):
        result = super()._before_family_removal()
        grants = self.env["matjari.family.grant"].sudo().search([("member_id", "in", self.ids), ("revoked", "=", False)])
        for grant in grants:
            grant._log(self.env.user, "member_removed")
        grants.write({"revoked": True})
        return result
