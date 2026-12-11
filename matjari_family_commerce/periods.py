"""Calendar periods in UTC, matching Odoo's stored timestamps."""
from datetime import timedelta

PERIODS = {"daily": "daily_limit", "weekly": "weekly_limit", "monthly": "monthly_limit"}


def bounds(period, now):
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "daily":
        return day, day + timedelta(days=1)
    if period == "weekly":
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=7)
    if period == "monthly":
        start = day.replace(day=1)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return start, end
    raise ValueError("Unknown period")
