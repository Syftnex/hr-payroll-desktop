"""Calendar helpers shared by routes and services.

``month_bounds`` moved verbatim from ``app.api.deps`` (which
re-exports it) so payroll services need not import the API layer.
"""

from datetime import date

from app.core.errors import DomainError


def month_bounds(month: str) -> tuple[date, date]:
    """[start, end) bounds for a canonical YYYY-MM month."""
    parts = month.split("-")
    try:
        if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2:
            raise ValueError("not YYYY-MM")
        year, mon = int(parts[0]), int(parts[1])
        start = date(year, mon, 1)
        end = date(year + (mon == 12), 1 if mon == 12 else mon + 1, 1)
    except ValueError as exc:
        raise DomainError(422, "invalid_month", "month must be YYYY-MM") from exc
    return start, end
