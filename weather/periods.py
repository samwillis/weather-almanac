"""Resolve complete historical periods independently of weather/API calls."""
import calendar
import re
from datetime import date, timedelta


class PeriodError(ValueError):
    pass


def resolve_period(selection, today):
    latest = today - timedelta(days=7)
    if selection is None:
        selection = {"kind": "latest"}
    if not isinstance(selection, dict):
        raise PeriodError("Choose the latest period, a calendar month, or a calendar week.")
    kind, value = selection.get("kind", "latest"), selection.get("value", "")
    try:
        if kind == "latest":
            start, end = latest - timedelta(days=29), latest
            value = ""
        elif kind == "month" and isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}", value):
            year, month = map(int, value.split("-"))
            start = date(year, month, 1)
            end = date(year, month, calendar.monthrange(year, month)[1])
        elif kind == "week" and isinstance(value, str) and re.fullmatch(r"\d{4}-W\d{2}", value):
            year, week = map(int, value.split("-W"))
            start, end = date.fromisocalendar(year, week, 1), date.fromisocalendar(year, week, 7)
        else:
            raise ValueError("Unknown period")
    except (ValueError, OverflowError):
        raise PeriodError("Choose a valid month or ISO week (Monday to Sunday).") from None
    if start < date(1950, 1, 1):
        raise PeriodError("Choose a period from 1950 onwards so ten preceding years are available.")
    if end > latest:
        raise PeriodError(
            f"Choose a complete period ending on or before {latest:%d %B %Y}. "
            "Historical data uses a seven-day availability buffer."
        )
    return start, end, {"kind": kind, "value": value}


def picker_defaults(today):
    latest = today - timedelta(days=7)
    previous_month = latest.replace(day=1) - timedelta(days=1)
    month = latest if latest.day == calendar.monthrange(latest.year, latest.month)[1] else previous_month
    sunday = latest - timedelta(days=(latest.weekday() + 1) % 7)
    iso = sunday.isocalendar()
    return {"default_month": month.strftime("%Y-%m"), "default_week": f"{iso.year:04d}-W{iso.week:02d}",
            "latest_date": latest.strftime("%d %B %Y")}
