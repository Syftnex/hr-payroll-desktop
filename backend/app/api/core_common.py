"""Shared input validators for setup and company settings.

Split out of the former ``core_routes`` module; validation rules
are unchanged.
"""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _validate_currency(value: str) -> str:
    code = value.strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise ValueError("currency must be a 3-letter code, for example PKR")
    return code


def _validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("timezone must be an IANA time zone name") from exc
    return value


def _validate_working_days(value: list[int]) -> list[int]:
    if any(day < 0 or day > 6 for day in value):
        raise ValueError("working_days must be 0-6 (0=Sunday)")
    return sorted(set(value))
