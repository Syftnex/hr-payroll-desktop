"""Shared leave day-count rules (pure; no HTTP, no DB).

One helper owns how leave days are counted so leave creation and the
payroll unpaid-leave deduction can never disagree:

- ``working`` (default): company working days only, excluding
  holidays — the historical leave-creation behaviour.
- ``calendar``: every calendar day in the range.

Fractional days stay consistent: a request stored with ``days`` that
differs from the counted days in its full range (e.g. 0.5 for a
half-day, 2.5 across three working days) is treated as a per-counted-
day weight of ``days / counted`` (capped at 1.0 per day), so the
portion falling inside a payroll month deducts proportionally. When
the range contains no counted days at all (explicit days over a
weekend under ``working``), the explicit days are spread evenly over
the calendar days of the range instead.
"""

from datetime import date, timedelta
from typing import Literal

DayCountMode = Literal["working", "calendar"]


def counted_dates(
    start: date,
    end: date,
    mode: str,
    working_days: set[int],
    holidays: set[date],
) -> list[date]:
    """Dates in [start, end] that count under ``mode``.

    ``working_days`` uses 0=Sunday..6=Saturday (company setting).
    """
    dates: list[date] = []
    day = start
    while day <= end:
        if mode == "calendar" or (
            (day.weekday() + 1) % 7 in working_days and day not in holidays
        ):
            dates.append(day)
        day += timedelta(days=1)
    return dates


def count_leave_days(
    start: date,
    end: date,
    mode: str,
    working_days: set[int],
    holidays: set[date],
) -> float:
    """Default day count for a new leave request."""
    return float(len(counted_dates(start, end, mode, working_days, holidays)))


def leave_day_weights(
    start: date,
    end: date,
    days: float,
    mode: str,
    working_days: set[int],
    holidays: set[date],
) -> dict[date, float]:
    """Per-date unpaid weight (0..1) for one leave request.

    The weights sum to ``days`` whenever the per-day cap does not
    bind (explicit days greater than the counted dates are capped at
    one full day per counted date, never more).
    """
    counted = counted_dates(start, end, mode, working_days, holidays)
    if counted:
        weight = min(1.0, days / len(counted)) if days > 0 else 0.0
        return {day: weight for day in counted}
    calendar_days = (end - start).days + 1
    if calendar_days <= 0 or days <= 0:
        return {}
    weight = min(1.0, days / calendar_days)
    return {start + timedelta(days=offset): weight for offset in range(calendar_days)}
