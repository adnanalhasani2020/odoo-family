import hashlib
import json
import math
import re

from odoo import api, fields, models, _, SUPERUSER_ID
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tools import float_compare


_CANCEL_TOKEN = object()


LINK_FIELDS = {"family_grant_id", "family_buyer_id", "family_request_key", "family_revision"}
ORDER_FIELDS = {"partner_id", "partner_invoice_id", "partner_shipping_id", "company_id",
                "pricelist_id", "currency_id", "fiscal_position_id", "payment_term_id",
                "order_line", "amount_total", "amount_tax", "amount_untaxed",
                "currency_rate", "date_order"}
LINE_FIELDS = {"order_id", "product_id", "product_template_id", "product_uom_id",
               "product_uom_qty", "price_unit", "technical_price_unit", "discount",
               "tax_ids", "display_type", "price_subtotal", "price_total", "price_tax",
               "is_downpayment", "combo_item_id", "linked_line_id"}


class SaleOrder(models.Model):
    _inherit = "sale.order"

    family_grant_id = fields.Many2one("matjari.family.grant", readonly=True, copy=False,
                                      ondelete="restrict", index=True)
    family_buyer_id = fields.Many2one("res.users", readonly=True, copy=False, ondelete="restrict")
    family_request_key = fields.Char(readonly=True, copy=False)
    family_revision = fields.Integer(default=0, readonly=True, copy=False)
    _family_request_unique = models.Constraint(
        "UNIQUE(family_buyer_id, family_request_key)", "Family request already exists.")

    @api.model
    def _family_quote(self, grant_id, request_key, lines):
        """Only this private service creates delegated quotations from the buyer session."""
        buyer = self.env["matjari.family"]._actor()
        if not isinstance(request_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", request_key):
            raise ValidationError(_("Invalid request key."))
        if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
            raise ValidationError(_("Invalid purchase lines."))
        quantities = {}
        for line in lines:
            if not isinstance(line, dict) or set(line) != {"product_id", "quantity"}:
                raise ValidationError(_("Only product and quantity may be supplied."))
            pid, qty = line["product_id"], line["quantity"]
            if type(pid) is not int or not 0 < pid <= 2147483647 or type(qty) not in (int, float) or not 0 < qty <= 1000000 or not math.isfinite(qty) or pid in quantities:
                raise ValidationError(_("Invalid or repeated purchase line."))
            quantities[pid] = qty

        grant = self.env["matjari.family.grant"].sudo().search([
            ("id", "=", grant_id), ("member_id.user_id", "=", buyer.id)], limit=1)
        if not grant:
            raise AccessError(_("Purchase permission unavailable."))
        grant.member_id.family_id._lock()
        grant.invalidate_recordset()
        grant.member_id.invalidate_recordset()
        grant.scope_id._lock()
        company = grant.scope_id.company_id
        orders = self.sudo().with_context({}, allowed_company_ids=[company.id]).with_company(company)
        previous = orders.search([("family_buyer_id", "=", buyer.id),
                                   ("family_request_key", "=", request_key)], limit=1)
        if previous:
            previous_lines = {l.product_id.id: l.product_uom_qty for l in previous.order_line if not l.display_type}
            if previous.family_grant_id.id != grant.id or previous_lines != quantities:
                raise ValidationError(_("Request key already used for a different purchase."))
            return previous._family_summary()

        sponsor = grant.member_id.family_id.owner_id
        products = grant._products(company, list(quantities))
        grant._check_purchase_policy(buyer, company, products)
        if any(p.type == "combo" for p in products):
            raise ValidationError(_("Combo products are not supported in this checkout."))
        # Native sale ORM computes commercial pricing, units, discounts and taxes.
        order = orders.create({
            "company_id": company.id, "partner_id": sponsor.partner_id.id,
            "order_line": [(0, 0, {"product_id": pid, "product_uom_qty": qty})
                           for pid, qty in quantities.items()],
        })
        # Do not allow generic RPC to attach or remove delegated identity.
        super(SaleOrder, order).write({"family_grant_id": grant.id,
                                      "family_buyer_id": buyer.id, "family_request_key": request_key})
        order._family_validate()
        if float_compare(grant._used() + order.amount_total, grant.limit_amount,
                         precision_rounding=grant.currency_id.rounding) > 0:
            raise ValidationError(_("Spending limit exceeded."))
        grant._check_purchase_limits(order.amount_total)
        grant._check_periodic_caps(order.amount_total)
        grant._check_shared_cap(order.amount_total)
        return order._family_summary()

    def _family_approval_digest(self):
        self.ensure_one()
        order = self.sudo()
        data = {"id": order.id, "company": order.company_id.id, "partner": order.partner_id.id,
                "invoice_partner": order.partner_invoice_id.id, "shipping_partner": order.partner_shipping_id.id,
                "currency": order.currency_id.id, "total": order.amount_total,
                "lines": [(l.id, l.product_id.id, l.product_uom_id.id, l.product_uom_qty,
                           l.price_unit, l.discount, sorted(l.tax_ids.ids), l.price_total)
                          for l in order.order_line.sorted("id") if not l.display_type]}
        return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()

    @api.model
    def _family_request_purchase(self, order_id):
        buyer = self.env["matjari.family"]._actor()
        order = self.sudo().search([("id", "=", order_id), ("family_buyer_id", "=", buyer.id),
                                    ("family_grant_id", "!=", False)], limit=1)
        if not order:
            raise AccessError(_("Order unavailable."))
        order._family_lock()
        if order.state not in ("draft", "sent"):
            raise ValidationError(_("Open purchase quotation required."))
        products = order._family_validate()
        return self.env["matjari.family.purchase.approval"]._request_document(
            order.family_grant_id, buyer, products, order.amount_total,
            order._family_reference(), order._family_approval_digest(), details={"lines": [
                {"product_id": l.product_id.id, "name": l.product_id.display_name,
                 "quantity": l.product_uom_qty, "unit": l.product_uom_id.name,
                 "unit_price": l.price_unit, "discount": l.discount, "total": l.price_total}
                for l in order.order_line if not l.display_type]})

    def _family_summary(self):
        self.ensure_one()
        return {"id": self.id, "reference": self.name, "state": self.state,
                "amount": self.amount_total, "currency": self.currency_id.name}

    @api.model
    def _family_own_orders(self, before_id=None):
        buyer = self.env["matjari.family"]._actor()
        domain = [("family_buyer_id", "=", buyer.id), ("family_grant_id", "!=", False)]
        if before_id:
            domain.append(("id", "<", before_id))
        orders = self.sudo().search(domain, limit=51, order="id desc")
        return {"orders": [o._family_summary() for o in orders[:50]],
                "next_before_id": orders[49].id if len(orders) > 50 else None}

    @api.model
    def _family_order_history(self, family_id, before_id=None):
        actor = self.env["matjari.family"]._actor()
        family = self.env["matjari.family"].sudo().browse(family_id).exists()
        if not family:
            raise AccessError(_("Family not available."))
        domain = [("family_grant_id.member_id.family_id", "=", family.id)]
        if family.owner_id != actor:
            membership = self.env["matjari.family.member"].sudo().search([
                ("family_id", "=", family.id), ("user_id", "=", actor.id)], limit=1)
            if not membership:
                raise AccessError(_("Family not available."))
            domain.append(("family_buyer_id", "=", actor.id))
        if before_id is not None:
            domain.append(("id", "<", before_id))
        orders = self.sudo().with_context({}).search(domain, limit=51, order="id desc")
        return {"orders": [dict(o._family_summary(), merchant=o.company_id.name,
                    membership_id=o.family_grant_id.member_id.id, buyer=o.family_buyer_id.name,
                    created_at=str(o.create_date), grant_id=o.family_grant_id.id)
                for o in orders[:50]], "next_before_id": orders[49].id if len(orders) > 50 else None}

    def _family_lock(self):
        for order in self.sorted("id"):
            order.flush_recordset(["family_revision"])
            order.env.cr.execute(
                "UPDATE sale_order SET family_revision = COALESCE(family_revision, 0) + 1 WHERE id = %s",
                [order.id])
            order.invalidate_recordset()
            order.order_line.invalidate_recordset()

    def _family_validate(self):
        self.ensure_one()
        order = self.sudo()
        grant = order.family_grant_id
        if not grant or order.family_buyer_id != grant.member_id.user_id or (
            order.partner_id != grant.member_id.family_id.owner_id.partner_id
            or order.company_id != grant.company_id or order.currency_id != grant.currency_id
            or order.currency_id != order.company_id.currency_id):
            raise ValidationError(_("Delegated order identity or currency mismatch."))
        commercial = order.order_line.filtered(lambda l: not l.display_type)
        if (not commercial or any(not l.product_id or l.product_uom_qty <= 0
                or l.price_unit < 0 or l.is_downpayment or l.product_id.type == "combo"
                or not 0 <= l.discount <= 100 for l in commercial)
                or not math.isfinite(order.amount_total) or order.amount_total <= 0):
            raise ValidationError(_("Unsupported or invalid delegated order lines."))
        return commercial.product_id

    def _family_reference(self):
        self.ensure_one()
        return "sale.order:%s" % self.id

    @api.model_create_multi
    def create(self, vals_list):
        if any(LINK_FIELDS.intersection(vals) for vals in vals_list) or any(
                "default_" + name in self.env.context for name in LINK_FIELDS):
            raise AccessError(_("Delegated identity must be assigned by family checkout."))
        return super().create(vals_list)

    def write(self, vals):
        if LINK_FIELDS.intersection(vals):
            raise AccessError(_("Delegated order identity cannot be edited."))
        linked = self.sudo().filtered("family_grant_id")
        if linked and (ORDER_FIELDS.intersection(vals) or "state" in vals):
            self.check_access("write")
            linked._family_lock()
            confirming = vals.get("state") == "sale"
            if ORDER_FIELDS.intersection(vals) - ({"date_order"} if confirming else set()):
                raise UserError(_("Create a new family quotation instead of editing its commercial terms."))
            for order in linked:
                if "state" not in vals or vals["state"] == order.state:
                    continue
                if order.state == "sale" and vals["state"] == "cancel" and self.env.context.get("_matjari_cancel_token") is _CANCEL_TOKEN:
                    continue
                if order.state == "sale" or order.state == "cancel":
                    raise UserError(_("Use the native cancellation workflow; cancelled family orders cannot be reopened."))
                if confirming:
                    reservation = self.env["matjari.family.spend"].sudo().search([
                        ("grant_id", "=", order.family_grant_id.id),
                        ("reference", "=", order._family_reference()), ("state", "=", "reserved")], limit=1)
                    if not reservation:
                        raise AccessError(_("Confirm through the delegated sale workflow."))
                elif vals["state"] not in ("draft", "sent", "cancel"):
                    raise UserError(_("Unsupported family order transition."))
        return super().write(vals)

    def action_confirm(self):
        self.check_access("write")
        linked = self.sudo().filtered("family_grant_id")
        if not linked:
            return super().action_confirm()
        linked._family_check_merchant()
        linked._family_lock()
        reservations = {}
        for order in linked:
            if order.state not in ("draft", "sent"):
                raise UserError(_("Only open family quotations may be confirmed."))
            products = order._family_validate()
            reservations[order.id] = order.family_grant_id._reserve(
                order.family_buyer_id, order.company_id, products, order.amount_total, order._family_reference(),
                order._family_approval_digest())
        result = super().action_confirm()
        for order in linked:
            products = order._family_validate()
            reservation = reservations[order.id]
            if (order.state != "sale" or set(products.ids) != set(reservation.product_ids.ids)
                    or float_compare(order.amount_total, reservation.amount,
                                     precision_rounding=order.currency_id.rounding)):
                raise ValidationError(_("Native confirmation changed the reserved purchase."))
            order.family_grant_id._settle(order._family_reference(), True)
        return result

    def _family_check_merchant(self):
        actor = self.env.user
        if self.env.uid != SUPERUSER_ID and (not actor.has_group("sales_team.group_sale_salesman")
                or not set(self.sudo().company_id.ids) <= set(actor.company_ids.ids)):
            raise AccessError(_("Only authorized merchant sales staff may manage family orders."))

    def _family_check_cancellable(self):
        """Conservative release: only unfulfilled service commitments."""
        self.ensure_one()
        order = self.sudo()
        if (order.invoice_ids or order.transaction_ids
                or any(line.product_id.type != "service" or line.qty_delivered
                       for line in order.order_line if not line.display_type)
                or ("picking_ids" in order._fields and order.picking_ids)):
            raise UserError(_("Family orders with goods, invoices, payments or delivery require the return/refund workflow."))

    def _action_cancel(self):
        self.check_access("write")
        linked = self.sudo().filtered("family_grant_id")
        if not linked:
            return super()._action_cancel()
        linked._family_check_merchant()
        linked._family_lock()
        committed = linked.filtered(lambda order: order.state == "sale")
        for order in committed:
            order._family_check_cancellable()
        # Only this private native workflow can authorize the state transition.
        # A JSON-RPC caller cannot construct this in-process object.
        result = super(SaleOrder, self.with_context(_matjari_cancel_token=_CANCEL_TOKEN))._action_cancel()
        for order in committed:
            order.invalidate_recordset()
            if order.state != "cancel":
                raise ValidationError(_("Native order cancellation did not complete."))
            order._family_check_cancellable()
            order.family_grant_id._release_cancelled_commitment(order._family_reference())
        return result

    def _create_invoices(self, *args, **kwargs):
        linked = self.sudo().filtered("family_grant_id")
        if linked:
            linked._family_lock()
            if any(order.state != "sale" for order in linked):
                raise UserError(_("Only confirmed family orders may be invoiced."))
        return super()._create_invoices(*args, **kwargs)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family(self):
        if self.sudo().filtered("family_grant_id"):
            raise UserError(_("Keep family orders for audit; cancel an unconfirmed quote instead."))


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.model_create_multi
    def create(self, vals_list):
        order_ids = [vals.get("order_id", self.env.context.get("default_order_id")) for vals in vals_list]
        if self.env["sale.order"].sudo().browse([i for i in order_ids if i]).filtered("family_grant_id"):
            raise UserError(_("Family order lines cannot be added after checkout."))
        lines = super().create(vals_list)
        if lines.sudo().order_id.filtered("family_grant_id"):
            raise UserError(_("Family order lines cannot be added after checkout."))
        return lines

    def write(self, vals):
        if LINE_FIELDS.intersection(vals):
            orders = self.sudo().order_id
            if vals.get("order_id"):
                orders |= self.env["sale.order"].sudo().browse(vals["order_id"])
            if orders.filtered("family_grant_id"):
                raise UserError(_("Family order commercial lines are immutable."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family(self):
        if self.sudo().order_id.filtered("family_grant_id"):
            raise UserError(_("Family order lines are retained for audit."))
