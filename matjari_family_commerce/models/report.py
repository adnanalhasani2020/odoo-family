from datetime import date, datetime, time, timedelta

from odoo import api, models, _
from odoo.exceptions import AccessError, ValidationError


class FamilySpend(models.Model):
    _inherit = "matjari.family.spend"

    @api.model
    def _report_domain(self, family_id, start_date, end_date, membership_id=None,
                       company_id=None, product_id=None):
        actor = self.env["matjari.family"]._actor()
        family = self.env["matjari.family"].sudo().browse(family_id).exists()
        if not family:
            raise AccessError(_("Family not available."))
        memberships = self.env["matjari.family.member"].sudo().search([("family_id", "=", family.id)])
        if family.owner_id.id != actor.id:
            # Members can see their own historic transactions after leaving.
            memberships = memberships.filtered(lambda m: m.user_id.id == actor.id)
            if not memberships:
                raise AccessError(_("Family not available."))
        if membership_id is not None:
            if membership_id not in memberships.ids:
                raise AccessError(_("Membership not available."))
            memberships = memberships.filtered(lambda m: m.id == membership_id)
        if not isinstance(start_date, str) or not isinstance(end_date, str):
            raise ValidationError(_("Enter UTC dates in YYYY-MM-DD format."))
        try:
            start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
            if start.isoformat() != start_date or end.isoformat() != end_date or not 0 <= (end-start).days <= 365:
                raise ValueError()
            lower = datetime.combine(start, time.min)
            upper = datetime.combine(end + timedelta(days=1), time.min)
        except (ValueError, OverflowError):
            raise ValidationError(_("Select a valid reporting period of at most 366 days."))
        domain = [("grant_id.member_id", "in", memberships.ids),
                  ("create_date", ">=", lower), ("create_date", "<", upper)]
        if company_id is not None:
            domain.append(("company_id", "=", company_id))
        if product_id is not None:
            domain.append(("product_ids", "in", [product_id]))
        return domain

    @api.model
    def _family_report(self, family_id, start_date, end_date, membership_id=None,
                       company_id=None, product_id=None, before_id=None):
        domain = self._report_domain(family_id, start_date, end_date, membership_id, company_id, product_id)
        spend = self.sudo().with_context({})
        groups = spend._read_group(domain, ["grant_id", "state"],
                                  ["amount:sum", "refunded_amount:sum", "__count"])
        currencies, members, merchants = {}, {}, {}

        def bucket(store, key, currency, extra):
            return store.setdefault(key, dict(extra, currency_id=currency.id, currency=currency.name,
                posted_count=0, reserved_count=0, released_count=0,
                posted_gross=0.0, posted_credit=0.0, posted_net=0.0,
                reserved_amount=0.0, released_amount=0.0))

        for grant, state, amount, credit, count in groups:
            currency = grant.currency_id
            member = grant.member_id
            merchant = grant.company_id
            for row in (bucket(currencies, currency.id, currency, {}),
                        bucket(members, (member.id, currency.id), currency,
                               {"membership_id": member.id, "member": member.user_id.name}),
                        bucket(merchants, (merchant.id, currency.id), currency,
                               {"company_id": merchant.id, "merchant": merchant.name})):
                row[state + "_count"] += count
                if state == "posted":
                    row["posted_gross"] += amount or 0
                    row["posted_credit"] += credit or 0
                    row["posted_net"] += (amount or 0) - (credit or 0)
                elif state == "reserved":
                    row["reserved_amount"] += amount or 0
                else:
                    row["released_amount"] += amount or 0
        for store in (currencies, members, merchants):
            for row in store.values():
                currency = self.env["res.currency"].sudo().browse(row["currency_id"])
                for field in ("posted_gross", "posted_credit", "posted_net", "reserved_amount", "released_amount"):
                    row[field] = currency.round(row[field])
        page_domain = list(domain)
        if before_id is not None:
            page_domain.append(("id", "<", before_id))
        records = spend.search(page_domain, order="id desc", limit=51)
        rows = [{"id": r.id, "grant_id": r.grant_id.id, "reference": r.reference,
                 "member": r.grant_id.member_id.user_id.name, "merchant": r.company_id.name,
                 "currency": r.currency_id.name, "state": r.state, "amount": r.amount,
                 "credited_amount": r.refunded_amount,
                 "net_commitment": r.currency_id.round(r.amount - r.refunded_amount) if r.state in ("reserved", "posted") else 0,
                 "created_at": str(r.create_date),
                 "products": [{"id": p.id, "name": p.display_name} for p in r.product_ids]}
                for r in records[:50]]
        return {"timezone": "UTC", "start_date": start_date, "end_date": end_date,
                "basis": "reservation_created_at_current_state", "product_filter": "whole_order",
                "currencies": list(currencies.values()), "members": list(members.values()),
                "merchants": list(merchants.values()), "rows": rows,
                "next_before_id": records[49].id if len(records) > 50 else None}
