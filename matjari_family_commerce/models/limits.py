"""Shared policy helpers; consume the existing family spend records."""
from odoo import _
from odoo.exceptions import ValidationError
from odoo.tools import float_compare

from ..periods import PERIODS, bounds


def period_domain(period, now):
    if not period:
        return []
    start, end = bounds(period, now)
    return [("create_date", ">=", start), ("create_date", "<", end)]


def period_values(record, limits, amount_value):
    if not isinstance(limits, dict) or not limits or set(limits) - set(PERIODS):
        raise ValidationError(record.env._("Invalid periodic limits."))
    now = record.env.cr.now()
    vals = {}
    for period, value in limits.items():
        cap = 0.0 if value is None else amount_value(value, record.currency_id)
        if cap and float_compare(cap, record._used(period, now),
                                 precision_rounding=record.currency_id.rounding) < 0:
            raise ValidationError(record.env._("Periodic limit cannot be below current usage."))
        vals[PERIODS[period]] = cap
    return vals


def period_summary(record):
    now = record.env.cr.now()
    out = {}
    for period, field in PERIODS.items():
        cap = record[field]
        start, end = bounds(period, now)
        used = record._used(period, now)
        out[period] = {"limit": cap or None, "used": used,
                       "remaining": record.currency_id.round(max(0, cap-used)) if cap else None,
                       "starts_at": str(start), "ends_at": str(end)}
    return out


def check_periods(record, amount):
    now = record.env.cr.now()
    for period, field in PERIODS.items():
        cap = record[field]
        if cap and float_compare(record._used(period, now) + amount, cap,
                                 precision_rounding=record.currency_id.rounding) > 0:
            raise ValidationError(record.env._("Spending limit exceeded for period: %s", period))


def commitment_total(spend, domain, currency):
    """Compute net reserved/posted commitments in the database, not Python.

    Group by currency so historical mixed currencies fail closed. ORM aggregation
    flushes pending values and participates in the same checkout transaction.
    """
    groups = spend.sudo().with_context({})._read_group(
        domain, ["currency_id"], ["amount:sum", "refunded_amount:sum"])
    if any(group_currency != currency for group_currency, _, _ in groups):
        raise ValidationError(_("Historical commitments use another currency."))
    return currency.round(sum((amount or 0) - (credit or 0)
                              for _, amount, credit in groups))
