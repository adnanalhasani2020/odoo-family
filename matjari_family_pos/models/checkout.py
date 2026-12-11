"""Restricted online checkout of native POS service orders."""
import hashlib
import json
import math
import secrets
from datetime import timedelta

from odoo import api, fields, models, _, SUPERUSER_ID
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_compare

_TOKEN = object()
_REFUND_TOKEN = object()
LINK_FIELDS = {"family_pos_grant_id", "family_pos_buyer_id", "family_pos_secret",
               "family_pos_digest", "family_pos_expires", "family_pos_status", "family_pos_revision",
               "family_pos_refund_id", "family_pos_refund_of_id", "family_pos_refund_ids",
               "family_pos_refund_key", "family_pos_refund_request"}
ORDER_FIELDS = {"state", "partner_id", "company_id", "session_id", "config_id", "currency_id",
                "pricelist_id", "fiscal_position_id", "lines", "payment_ids", "amount_total",
                "amount_tax", "amount_paid", "amount_return", "amount_difference", "date_order",
                "uuid", "is_refund", "to_invoice", "tip_amount", "is_tipped", "account_move"}
LINE_FIELDS = {"order_id", "product_id", "qty", "price_unit", "discount", "tax_ids",
               "price_subtotal", "price_subtotal_incl", "refunded_orderline_id"}


class PosOrder(models.Model):
    _inherit = "pos.order"

    family_pos_grant_id = fields.Many2one("matjari.family.grant", readonly=True, copy=False, ondelete="restrict",
                                         groups="point_of_sale.group_pos_manager")
    family_pos_buyer_id = fields.Many2one("res.users", readonly=True, copy=False, ondelete="restrict",
                                         groups="point_of_sale.group_pos_manager")
    family_pos_secret = fields.Char(readonly=True, copy=False, index=True, groups="point_of_sale.group_pos_manager")
    family_pos_digest = fields.Char(readonly=True, copy=False, groups="point_of_sale.group_pos_manager")
    family_pos_expires = fields.Datetime(readonly=True, copy=False, groups="point_of_sale.group_pos_manager")
    family_pos_status = fields.Selection([("pending", "Awaiting member"), ("accepted", "Accepted"),
        ("committed", "Committed"), ("declined", "Declined"), ("cancelled", "Cancelled")], readonly=True, copy=False,
        groups="point_of_sale.group_pos_manager")
    family_pos_revision = fields.Integer(default=0, readonly=True, copy=False)
    family_pos_refund_id = fields.Many2one("pos.order", readonly=True, copy=False, ondelete="restrict",
        groups="point_of_sale.group_pos_manager")
    family_pos_refund_of_id = fields.Many2one("pos.order", readonly=True, copy=False, ondelete="restrict",
        groups="point_of_sale.group_pos_manager")

    family_pos_refund_ids = fields.One2many("pos.order", "family_pos_refund_of_id",
        readonly=True, copy=False, groups="point_of_sale.group_pos_manager")
    family_pos_refund_key = fields.Char(readonly=True, copy=False,
        groups="point_of_sale.group_pos_manager")
    family_pos_refund_request = fields.Json(readonly=True, copy=False,
        groups="point_of_sale.group_pos_manager")

    def _family_pos_lock(self):
        for order in self.sudo().sorted("id"):
            order.flush_recordset(["family_pos_revision"])
            order.env.cr.execute(
                "UPDATE pos_order SET family_pos_revision = COALESCE(family_pos_revision, 0) + 1 WHERE id = %s",
                [order.id])
            order.invalidate_recordset()
            order.lines.invalidate_recordset()
            order.payment_ids.invalidate_recordset()

    def _family_pos_manager(self):
        self.ensure_one()
        self.check_access("write")
        if self.env.uid != SUPERUSER_ID and (not self.env.user.has_group("point_of_sale.group_pos_manager")
                or self.company_id not in self.env.user.company_ids):
            raise AccessError(_("Authorized POS manager required."))

    def _family_pos_reference(self):
        self.ensure_one()
        return "pos.order:%s" % self.id

    def _family_pos_validate_products(self):
        if any(l.product_id.type != "service" for l in self.lines):
            raise ValidationError(_("Install a reviewed family POS stock adapter for goods."))

    def _family_pos_validate_refund_products(self, previous):
        if any(l.product_id.type != "service" for l in self.lines):
            raise ValidationError(_("Install a reviewed family POS stock refund adapter for goods."))

    def _family_pos_validate_refund_delivery(self, refund):
        """Optional stock adapter proves actual return before recording credit."""
        return

    def _family_pos_validate_delivery(self):
        """Optional native stock adapter verifies completion before cap settlement."""
        return

    def _family_pos_check(self, grant):
        self.ensure_one()
        order = self.sudo()
        if (order.state != "draft" or order.session_id.state != "opened"
                or order.config_id.current_session_id != order.session_id
                or order.company_id != grant.company_id
                or order.config_id.company_id != grant.company_id
                or order.currency_id != grant.currency_id
                or order.partner_id != grant.member_id.family_id.owner_id.partner_id
                or order.config_id.cash_rounding or order.is_refund or order.account_move
                or not order.config_id.journal_id):
            raise ValidationError(_("Unsupported family POS order or session."))
        if not order.lines or len(order.lines) > 100:
            raise ValidationError(_("Invalid POS order lines."))
        order._family_pos_validate_products()
        for line in order.lines:
            if (not line.product_id.available_in_pos
                    or line.refunded_orderline_id or not math.isfinite(line.qty) or not 0 < line.qty <= 1000000
                    or not math.isfinite(line.price_unit) or line.price_unit < 0
                    or not math.isfinite(line.discount) or not 0 <= line.discount <= 100):
                raise ValidationError(_("Only regular positive purchase lines are supported."))
        if order.is_tipped or order.tip_amount:
            raise ValidationError(_("Tips are not supported."))
        grant._check_purchase_policy(grant.member_id.user_id, order.company_id, order.lines.product_id)
        if order.config_id.iface_available_categ_ids:
            categories = self.env["pos.category"].sudo().search([
                ("id", "child_of", order.config_id.iface_available_categ_ids.ids)])
            if any(not (p.pos_categ_ids & categories) for p in order.lines.product_id):
                raise ValidationError(_("Product category unavailable in this point of sale."))
        methods = order.config_id.payment_method_ids.filtered(lambda p: p.type == "pay_later")
        if len(methods) != 1 or methods.company_id != order.company_id:
            raise ValidationError(_("Configure exactly one native customer-account payment method."))
        return methods

    def _family_pos_snapshot(self):
        self.ensure_one()
        order = self.sudo()
        # Native order tax engine computes totals from merchant-authored draft
        # price/tax lines. Never take a total or payment from the member API.
        summary = {"id": order.id, "merchant": order.company_id.name,
                   "currency": order.currency_id.name, "amount": order.amount_total,
                   "lines": [{"id": line.id, "product_id": line.product_id.id,
                     "name": line.product_id.display_name, "quantity": line.qty,
                     "price": line.price_unit, "discount": line.discount,
                     "tax_ids": sorted(line.tax_ids.ids)} for line in order.lines.sorted("id")]}
        # Localized display names are not part of the consent digest.
        identity = {"order": order.id, "company": order.company_id.id,
                    "currency": order.currency_id.id, "customer": order.partner_id.id,
                    "session": order.session_id.id, "config": order.config_id.id,
                    "pricelist": order.pricelist_id.id, "fiscal": order.fiscal_position_id.id,
                    "total": order.amount_total,
                    "lines": [{k: v for k, v in line.items() if k != "name"} for line in summary["lines"]]}
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True, allow_nan=False).encode()).hexdigest()
        return summary, digest

    def action_family_pos_prepare(self, grant_id):
        """Manager-only RPC: bind an existing saved draft to an intended member."""
        self.ensure_one()
        self._family_pos_manager()
        if type(grant_id) is not int or grant_id <= 0:
            raise ValidationError(_("Invalid permission."))
        order = self.sudo().with_context({})
        order._family_pos_lock()
        if order.family_pos_status or order.payment_ids:
            raise ValidationError(_("Use a new unpaid POS draft."))
        grant = self.env["matjari.family.grant"].sudo().with_context({}).browse(grant_id).exists()
        if not grant:
            raise ValidationError(_("Permission unavailable."))
        grant.member_id.family_id._lock()
        grant.scope_id._lock()
        order._family_pos_check(grant)
        order._compute_prices()
        if not math.isfinite(order.amount_total) or order.amount_total <= 0:
            raise ValidationError(_("Positive purchase total required."))
        summary, digest = order._family_pos_snapshot()
        secret = secrets.token_urlsafe(32)
        super(PosOrder, order).write({
            "family_pos_grant_id": grant.id, "family_pos_buyer_id": grant.member_id.user_id.id,
            "family_pos_secret": hashlib.sha256(secret.encode()).hexdigest(),
            "family_pos_digest": digest, "family_pos_status": "pending",
            "family_pos_expires": min(fields.Datetime.now() + timedelta(minutes=10), grant.ends_at)})
        return dict(summary, code=secret, expires_at=str(order.family_pos_expires))

    def action_family_pos_refresh_challenge(self):
        """Rotate a lost or expired challenge on an unchanged unpaid draft."""
        self.ensure_one()
        self._family_pos_manager()
        order = self.sudo().with_context({})
        order._family_pos_lock()
        if (order.family_pos_status != "pending" or order.payment_ids
                or not order.family_pos_grant_id):
            raise ValidationError(_("Only a pending unpaid checkout can renew its challenge."))
        grant = order.family_pos_grant_id
        grant.member_id.family_id._lock()
        grant.scope_id._lock()
        order._family_pos_check(grant)
        order.with_context(_family_pos_token=_TOKEN)._compute_prices()
        summary, digest = order._family_pos_snapshot()
        if digest != order.family_pos_digest:
            raise ValidationError(_("Order changed. Request a new checkout."))
        secret = secrets.token_urlsafe(32)
        super(PosOrder, order).write({
            "family_pos_secret": hashlib.sha256(secret.encode()).hexdigest(),
            "family_pos_expires": min(fields.Datetime.now() + timedelta(minutes=10), grant.ends_at)})
        return dict(summary, code=secret, expires_at=str(order.family_pos_expires))

    @api.model
    def _family_pos_member_order(self, order_id, code):
        actor = self.env["matjari.family"]._actor()
        if not isinstance(code, str) or not 32 <= len(code) <= 80:
            raise AccessError(_("Checkout unavailable."))
        order = self.sudo().with_context({}).search([
            ("id", "=", order_id), ("family_pos_buyer_id", "=", actor.id)], limit=1)
        if not order:
            raise AccessError(_("Checkout unavailable."))
        order._family_pos_lock()
        if (not order.family_pos_secret or not secrets.compare_digest(order.family_pos_secret,
                hashlib.sha256(code.encode()).hexdigest())
                or order.family_pos_status not in ("pending", "accepted")
                or order.family_pos_expires <= fields.Datetime.now()):
            raise AccessError(_("Checkout unavailable or expired."))
        return order

    @api.model
    def _family_pos_consent(self, order_id, code, digest=None):
        order = self._family_pos_member_order(order_id, code)
        grant = order.family_pos_grant_id
        grant.member_id.family_id._lock()
        grant.scope_id._lock()
        order._family_pos_check(grant)
        if order.payment_ids:
            raise ValidationError(_("Unexpected payment on pending family order."))
        order.with_context(_family_pos_token=_TOKEN)._compute_prices()
        summary, current = order._family_pos_snapshot()
        if current != order.family_pos_digest:
            raise ValidationError(_("Order changed. Request a new checkout."))
        if digest is not None:
            if not isinstance(digest, str) or not secrets.compare_digest(digest, current):
                raise ValidationError(_("Confirm the current order details."))
            super(PosOrder, order).write({"family_pos_status": "accepted"})
            if grant.require_purchase_approval:
                summary["purchase_approval"] = self.env["matjari.family.purchase.approval"]._request_document(
                    grant, grant.member_id.user_id, order.lines.product_id, order.amount_total,
                    order._family_pos_reference(), current, order.family_pos_expires,
                    details={"lines": summary["lines"]})
        return dict(summary, digest=current, state=order.family_pos_status,
                    expires_at=str(order.family_pos_expires), reserved=False)

    @api.model
    def _family_pos_decline(self, order_id, code):
        order = self._family_pos_member_order(order_id, code)
        if order.state != "draft" or order.payment_ids:
            raise ValidationError(_("Only an unpaid checkout can be declined."))
        # Keep the native draft locked until a manager cancels it.
        super(PosOrder, order).write({"family_pos_status": "declined", "family_pos_secret": False})
        return {"id": order.id, "state": "declined", "reserved": False}

    @api.model
    def _family_pos_history(self, before_id=None):
        actor = self.env["matjari.family"]._actor()
        domain = [("family_pos_grant_id", "!=", False), "|",
                  ("family_pos_buyer_id", "=", actor.id),
                  ("family_pos_grant_id.member_id.family_id.owner_id", "=", actor.id)]
        if before_id is not None:
            domain.append(("id", "<", before_id))
        orders = self.sudo().search(domain, limit=51, order="id desc")
        now = fields.Datetime.now()
        rows = []
        for order in orders[:50]:
            state = order.family_pos_status
            if state in ("pending", "accepted") and order.family_pos_expires <= now:
                state = "expired"
            if order.family_pos_refund_of_id:
                state = "refund_committed"
            elif order.family_pos_refund_id:
                state = "refunded"
            elif order.family_pos_refund_ids:
                state = "refunded" if all(float_compare(l.refunded_qty, l.qty, precision_digits=6) == 0
                    for l in order.lines) else "partially_refunded"
            rows.append({"id": order.id, "state": state, "merchant": order.company_id.name,
                         "refund_order_id": order.family_pos_refund_id.id or None,
                         "original_order_id": order.family_pos_refund_of_id.id or None,
                         "refund_order_ids": order.family_pos_refund_ids.ids,
                         "currency": order.currency_id.name, "amount": order.amount_total,
                         "created_at": str(order.create_date),
                         "expires_at": str(order.family_pos_expires or ""),
                         "grant_id": order.family_pos_grant_id.id,
                         "native_order_state": order.state})
        return {"rows": rows, "next_before_id": orders[49].id if len(orders) > 50 else None}

    def _refund(self):
        # Until native POS refund accounting and cap release are implemented,
        # never allow a standard refund to bypass the family workflow.
        self.check_access("read")
        self._family_pos_lock()
        if self.sudo().filtered("family_pos_status"):
            raise UserError(_("Family POS refunds require the dedicated correction workflow."))
        return super()._refund()

    def action_family_pos_full_refund(self):
        """Atomically reverse an entire committed on-account service purchase.

        No client amount, product list, cash reimbursement, or new ledger.
        Requires both merchant POS and accounting authority.
        """
        return self._family_pos_refund(None, None)

    def action_family_pos_partial_refund(self, request_key, lines):
        """Merchant submits only original line IDs and quantities, never prices."""
        self.ensure_one()
        self._family_pos_manager()
        if (not isinstance(request_key, str) or not 16 <= len(request_key) <= 100
                or not request_key.isascii() or not all(c.isalnum() or c in "-_" for c in request_key)
                or not isinstance(lines, list) or not 1 <= len(lines) <= 100):
            raise ValidationError(_("Invalid refund request."))
        selected = {}
        for item in lines:
            if not isinstance(item, dict) or set(item) != {"line_id", "quantity"}:
                raise ValidationError(_("Select original lines and refund quantities only."))
            lid, qty = item["line_id"], item["quantity"]
            if (type(lid) is not int or not 0 < lid <= 2147483647 or lid in selected
                    or type(qty) not in (float, int) or not 0 < qty <= 1000000
                    or not math.isfinite(qty) or qty != round(qty, 6)):
                raise ValidationError(_("Invalid refund quantity or line."))
            selected[lid] = qty
        return self._family_pos_refund(request_key, selected)

    def _family_pos_refund(self, request_key, selected):
        self.ensure_one()
        self._family_pos_manager()
        if self.env.uid != SUPERUSER_ID and not self.env.user.has_group("account.group_account_manager"):
            raise AccessError(_("An authorized accounting manager is required."))
        order = self.sudo().with_context({})
        order._family_pos_lock()
        if order.family_pos_refund_of_id:
            raise ValidationError(_("A family refund cannot itself be refunded."))
        previous = order.family_pos_refund_ids
        request = {str(k): v for k, v in (selected or {}).items()}
        existing = (previous.filtered(lambda r: r.family_pos_refund_key == request_key)
                    if request_key else order.family_pos_refund_id)
        if existing:
            if (len(existing) != 1 or existing.family_pos_refund_of_id != order
                    or existing.account_move.state != "posted"
                    or (request_key and existing.family_pos_refund_request != request)):
                raise ValidationError(_("Existing refund or request key requires review."))
            return {"id": existing.id, "invoice_id": existing.account_move.id, "state": "refunded"}
        if not request_key and previous:
            raise ValidationError(_("Use partial refunds for the remaining quantities."))
        grant = order.family_pos_grant_id
        if order.family_pos_status != "committed" or not grant or order.state not in ("paid", "done"):
            raise ValidationError(_("Committed family POS purchase required."))
        grant.member_id.family_id._lock()
        grant.scope_id._lock()
        invoice = order.account_move
        session = order.config_id.current_session_id
        method = order.payment_ids.payment_method_id
        rounding = order.currency_id.rounding
        if (not invoice or invoice.state != "posted" or invoice.move_type != "out_invoice"
                or invoice.pos_order_ids != order or invoice.company_id != order.company_id
                or invoice.currency_id != order.currency_id or order.currency_id != grant.currency_id
                or not session or session.state != "opened" or session.company_id != order.company_id
                or len(order.payment_ids) != 1 or method.type != "pay_later"
                or method not in order.config_id.payment_method_ids
                or order.config_id.cash_rounding or order.is_tipped or order.is_refund
                or not order.lines or any(l.qty <= 0 for l in order.lines)
                or invoice.reversal_move_ids.filtered(lambda m: m.state != "cancel") != previous.account_move
                or order.lines.refund_orderline_ids.order_id != previous
                or float_compare(invoice.amount_total, order.amount_total, precision_rounding=rounding)
                or float_compare(order.payment_ids.amount, order.amount_total, precision_rounding=rounding)):
            raise ValidationError(_("Unsupported or already corrected family POS purchase."))
        spend = self.env["matjari.family.spend"].sudo().search([
            ("grant_id", "=", grant.id), ("reference", "=", order._family_pos_reference()),
            ("state", "=", "posted")], limit=1)
        if (not spend or spend.amount <= 0
                or float_compare(spend.amount, invoice.amount_total, precision_rounding=rounding)):
            raise ValidationError(_("Original family commitment does not match the invoice."))
        if any(r.state not in ("paid", "done") or r.family_pos_status != "committed"
                or r.family_pos_grant_id != grant or r.account_move.state != "posted"
                or r.account_move.move_type != "out_refund" or r.account_move.reversed_entry_id != invoice
                or r.currency_id != order.currency_id or r.account_move.currency_id != order.currency_id
                or r.account_move.reversal_move_ids.filtered(lambda m: m.state != "cancel")
                or float_compare(r.account_move.amount_total, -r.amount_total, precision_rounding=rounding)
                for r in previous):
            raise ValidationError(_("Previous refund evidence requires accounting review."))
        order._family_pos_validate_refund_products(previous)
        prior_credit = order.currency_id.round(sum(previous.account_move.mapped("amount_total")))
        if float_compare(prior_credit, spend.refunded_amount, precision_rounding=rounding):
            raise ValidationError(_("Previous refunds do not match the credited commitment."))
        remaining = {l.id: l.qty - l.refunded_qty for l in order.lines
                     if float_compare(l.qty, l.refunded_qty, precision_digits=6) > 0}
        requested = remaining if selected is None else selected
        if not requested or any(lid not in remaining or qty > remaining[lid]
                                for lid, qty in requested.items()):
            raise ValidationError(_("Refund exceeds the remaining original quantity."))
        working = order.with_context(_family_pos_token=_TOKEN, _family_pos_refund_token=_REFUND_TOKEN,
            _family_pos_refund_original=order.id, allowed_company_ids=[order.company_id.id],
            generate_pdf=False).with_company(order.company_id)
        refund = super(PosOrder, working)._refund()
        if (len(refund) != 1 or refund.state != "draft" or refund.payment_ids
                or refund.partner_id != order.partner_id or refund.company_id != order.company_id
                or refund.currency_id != order.currency_id or refund.session_id != session
                or not refund.is_refund or len(refund.lines) != len(remaining)
                or set(refund.lines.refunded_orderline_id.ids) != set(remaining)):
            raise ValidationError(_("Native refund does not match the original order."))
        for line in refund.lines:
            original = line.refunded_orderline_id
            if (line.product_id != original.product_id or line.price_unit != original.price_unit
                    or line.discount != original.discount or line.tax_ids != original.tax_ids
                    or float_compare(line.qty, -remaining[original.id], precision_digits=6)):
                raise ValidationError(_("Native refund lines do not match the original purchase."))
            if original.id not in requested:
                line.unlink()
            elif line.qty != -requested[original.id]:
                line.write({"qty": -requested[original.id]})
                line._onchange_amount_line_all()
        refund._compute_prices()
        # Partial credits must preserve the original tax-inclusive line value.
        # A changed tax configuration or non-proportional rounding fails closed.
        if selected is not None:
            for line in refund.lines:
                source = line.refunded_orderline_id
                expected = order.currency_id.round(abs(source.price_subtotal_incl) *
                                                    requested[source.id] / source.qty)
                if float_compare(abs(line.price_subtotal_incl), expected, precision_rounding=rounding):
                    raise ValidationError(_("Refund pricing differs from the original tax-inclusive value."))
        amount = order.currency_id.round(-refund.amount_total)
        cumulative = order.currency_id.round(prior_credit + amount)
        if all(float_compare(requested.get(lid, 0), qty, precision_digits=6) == 0
               for lid, qty in remaining.items()) and float_compare(cumulative, spend.amount,
                                                                  precision_rounding=rounding):
            raise ValidationError(_("Final refund must match the original commitment."))
        if (not math.isfinite(amount) or amount <= 0
                or float_compare(cumulative, spend.amount, precision_rounding=rounding) > 0
                or (selected is None and float_compare(amount, spend.amount, precision_rounding=rounding))):
            raise ValidationError(_("Refund amount does not match the family commitment."))
        refund.write({"to_invoice": True})
        refund.add_payment({"pos_order_id": refund.id, "payment_method_id": method.id,
                            "amount": -amount})
        refund._process_saved_order(False)
        note = refund.account_move
        if (refund.state not in ("paid", "done") or not note or note.state != "posted"
                or note.move_type != "out_refund" or note.reversed_entry_id != invoice
                or note.partner_id != invoice.partner_id or note.company_id != invoice.company_id
                or note.currency_id != invoice.currency_id or note.pos_order_ids != refund
                or len(refund.payment_ids) != 1 or refund.payment_ids.payment_method_id != method
                or float_compare(refund.payment_ids.amount, -amount, precision_rounding=rounding)
                or float_compare(note.amount_total, amount, precision_rounding=rounding)):
            raise ValidationError(_("Native POS refund did not produce the expected posted credit."))
        working._family_pos_validate_refund_delivery(refund)
        # Credit only after the native refund and its invoice have been posted.
        grant._record_native_credit(order._family_pos_reference(), cumulative, "account.move:%s" % note.id)
        super(PosOrder, refund).write({"family_pos_grant_id": grant.id,
            "family_pos_buyer_id": order.family_pos_buyer_id.id, "family_pos_status": "committed",
            "family_pos_refund_of_id": order.id,
            "family_pos_refund_key": request_key or False,
            "family_pos_refund_request": request})
        if selected is None:
            super(PosOrder, order).write({"family_pos_refund_id": refund.id})
        return {"id": refund.id, "invoice_id": note.id, "state": "refunded"}

    def action_family_pos_finalize(self):
        self.ensure_one()
        self._family_pos_manager()
        order = self.with_context({}).sudo()
        order._family_pos_lock()
        if order.family_pos_status == "committed":
            return {"id": order.id, "state": order.state}
        if (order.family_pos_status != "accepted" or not order.family_pos_expires
                or order.family_pos_expires <= fields.Datetime.now() or order.payment_ids):
            raise ValidationError(_("Fresh member consent and unpaid order required."))
        grant = order.family_pos_grant_id
        grant.member_id.family_id._lock()
        grant.scope_id._lock()
        method = order._family_pos_check(grant)
        working = order.with_context(_family_pos_token=_TOKEN, allowed_company_ids=[order.company_id.id],
                                     generate_pdf=False).with_company(order.company_id)
        working._compute_prices()
        summary, digest = working._family_pos_snapshot()
        if digest != order.family_pos_digest:
            raise ValidationError(_("Order changed after consent."))
        amount = summary["amount"]
        spend = grant._reserve(order.family_pos_buyer_id, order.company_id,
                               order.lines.product_id, amount, order._family_pos_reference(), digest)
        # Native customer-account payment and invoice, not a cash payment.
        working.write({"to_invoice": True})
        working.add_payment({"pos_order_id": order.id, "payment_method_id": method.id,
                             "amount": amount})
        working._process_saved_order(False)
        if (working.state not in ("paid", "done") or not working.account_move
                or working.account_move.state != "posted"
                or float_compare(working.amount_total, spend.amount, precision_rounding=order.currency_id.rounding)
                or float_compare(working.account_move.amount_total, spend.amount, precision_rounding=order.currency_id.rounding)):
            raise ValidationError(_("Native POS finalization did not preserve the approved purchase."))
        working._family_pos_validate_delivery()
        grant._settle(order._family_pos_reference(), True)
        super(PosOrder, order).write({"family_pos_status": "committed", "family_pos_secret": False})
        return {"id": order.id, "state": working.state}

    def action_family_pos_abort(self):
        self.ensure_one()
        self._family_pos_manager()
        order = self.sudo()
        order._family_pos_lock()
        if order.family_pos_status not in ("pending", "accepted", "declined") or order.state != "draft" or order.payment_ids:
            raise ValidationError(_("Only unpaid pending family drafts can be cancelled."))
        order.with_context(_family_pos_token=_TOKEN, active_ids=order.ids).action_pos_order_cancel()
        order.invalidate_recordset()
        if order.state != "cancel":
            raise ValidationError(_("Native cancellation did not complete."))
        super(PosOrder, order).write({"family_pos_status": "cancelled", "family_pos_secret": False})
        return True

    def _family_pos_guard(self):
        if self.env.context.get("_family_pos_token") is _TOKEN:
            return
        self._family_pos_lock()
        if self.sudo().filtered("family_pos_status"):
            raise UserError(_("Use the online family POS workflow; linked orders are protected."))

    @api.model_create_multi
    def create(self, vals_list):
        if any(LINK_FIELDS & set(v) for v in vals_list) or any("default_" + k in self.env.context for k in LINK_FIELDS):
            raise AccessError(_("Family POS identity is server controlled."))
        return super().create(vals_list)

    def write(self, vals):
        if LINK_FIELDS & set(vals):
            raise AccessError(_("Family POS identity cannot be edited."))
        if ORDER_FIELDS & set(vals) and self.env.context.get("_family_pos_token") is not _TOKEN:
            self.check_access("write")
            self._family_pos_lock()
            linked = self.sudo().filtered("family_pos_status")
            # Native session posting may move a committed paid order to done.
            if linked and not (set(vals) == {"state"} and vals["state"] == "done"
                               and all(o.family_pos_status == "committed" and o.state == "paid" for o in linked)):
                raise UserError(_("Use the online family POS workflow; linked orders are protected."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos(self):
        self._family_pos_guard()


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    @api.model
    def _family_guard_refund_sources(self, sources):
        orders = sources.sudo().order_id
        orders._family_pos_lock()
        linked = orders.filtered("family_pos_status")
        if (linked and not (self.env.context.get("_family_pos_refund_token") is _REFUND_TOKEN
                and linked.ids == [self.env.context.get("_family_pos_refund_original")])):
            raise UserError(_("Refunding a family POS order requires the dedicated correction workflow."))

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(["order_id", "refunded_orderline_id"])
        effective = [dict(defaults, **vals) for vals in vals_list]
        orders = self.env["pos.order"].browse([v["order_id"] for v in effective if v.get("order_id")])
        orders._family_pos_guard()
        self._family_guard_refund_sources(self.browse([
            v["refunded_orderline_id"] for v in effective if v.get("refunded_orderline_id")]))
        lines = super().create(vals_list)
        lines.order_id._family_pos_guard()
        self._family_guard_refund_sources(lines.refunded_orderline_id)
        return lines

    def write(self, vals):
        if LINE_FIELDS & set(vals):
            self.check_access("write")
            orders = self.order_id | self.env["pos.order"].browse(vals.get("order_id") or [])
            orders._family_pos_guard()
            sources = self.refunded_orderline_id | self.browse(vals.get("refunded_orderline_id") or [])
            self._family_guard_refund_sources(sources)
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos(self):
        self.order_id._family_pos_guard()


class PosPayment(models.Model):
    _inherit = "pos.payment"

    @api.model_create_multi
    def create(self, vals_list):
        self.env["pos.order"].browse([v["pos_order_id"] for v in vals_list if v.get("pos_order_id")])._family_pos_guard()
        return super().create(vals_list)

    def write(self, vals):
        if {"pos_order_id", "amount", "amount_currency", "foreign_currency_id", "payment_method_id"} & set(vals):
            self.check_access("write")
            (self.pos_order_id | self.env["pos.order"].browse(vals.get("pos_order_id") or []))._family_pos_guard()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_family_pos(self):
        self.pos_order_id._family_pos_guard()
