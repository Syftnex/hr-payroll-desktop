"""Pure payroll calculation (no HTTP, no DB) — standards: payroll math pure.

Rules:
- gross = basic + earning components
- unpaid absence deduction = round_half_up(basic / divisor_days * unpaid_days)
  where unpaid_days counts absent days (1.0), approved unpaid-leave days (1.0)
  and half days (0.5), de-duplicated by date by the caller.
- deductions = deduction components + unpaid absence deduction
- net = gross - deductions (may be negative; caller warns)
All money is integer minor units.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

ComponentKind = Literal["earning", "deduction"]


def as_component_kind(value: str) -> ComponentKind:
    """Narrow a stored kind string (DB check constraint guarantees
    earning/deduction) to the literal type, failing loud on corrupt
    data instead of silently treating it as either side."""
    if value == "earning":
        return "earning"
    if value == "deduction":
        return "deduction"
    raise ValueError(f"invalid component kind: {value}")


@dataclass(frozen=True)
class Component:
    name: str
    kind: ComponentKind
    amount_minor: int
    # Explicit flag, never inferred by matching name/kind/amount: a
    # structure component equal to a one-time item must not be
    # preserved as one-time on recompute (it would multiply).
    is_one_time: bool = False


@dataclass(frozen=True)
class PayrollResult:
    basic_minor: int
    gross_minor: int
    deductions_minor: int
    net_minor: int
    unpaid_days: float
    unpaid_deduction_minor: int
    components: tuple[Component, ...] = ()


def unpaid_deduction(basic_minor: int, unpaid_days: float, divisor_days: int) -> int:
    if divisor_days <= 0:
        raise ValueError("divisor_days must be positive")
    if unpaid_days < 0:
        raise ValueError("unpaid_days must be >= 0")
    if unpaid_days == 0 or basic_minor <= 0:
        return 0
    value = (
        Decimal(basic_minor) / Decimal(divisor_days) * Decimal(str(unpaid_days))
    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(value)


def calculate(
    basic_minor: int,
    components: list[Component],
    unpaid_days: float,
    divisor_days: int,
) -> PayrollResult:
    if basic_minor < 0:
        raise ValueError("basic_minor must be >= 0")
    for comp in components:
        if comp.kind not in ("earning", "deduction"):
            raise ValueError(f"invalid component kind: {comp.kind}")
        if comp.amount_minor < 0:
            raise ValueError("component amount_minor must be >= 0")
    earnings = sum(c.amount_minor for c in components if c.kind == "earning")
    deductions = sum(c.amount_minor for c in components if c.kind == "deduction")
    absence = unpaid_deduction(basic_minor, unpaid_days, divisor_days)
    all_components = list(components)
    if absence > 0:
        all_components.append(Component("Unpaid absence", "deduction", absence))
    gross = basic_minor + earnings
    total_deductions = deductions + absence
    return PayrollResult(
        basic_minor=basic_minor,
        gross_minor=gross,
        deductions_minor=total_deductions,
        net_minor=gross - total_deductions,
        unpaid_days=unpaid_days,
        unpaid_deduction_minor=absence,
        components=tuple(all_components),
    )


def totals_from_components(
    basic_minor: int, components: list[Component]
) -> tuple[int, int, int]:
    """(gross, deductions, net) from already-materialised line components."""
    for comp in components:
        if comp.kind not in ("earning", "deduction"):
            raise ValueError(f"invalid component kind: {comp.kind}")
        if comp.amount_minor < 0:
            raise ValueError("component amount_minor must be >= 0")
    gross = basic_minor + sum(c.amount_minor for c in components if c.kind == "earning")
    deductions = sum(c.amount_minor for c in components if c.kind == "deduction")
    return gross, deductions, gross - deductions


def prorate_minor(amount_minor: int, employed_days: int, month_days: int) -> int:
    """Pro-rata share of a monthly amount for part-month employment.

    Round half up to whole minor units; a full month returns the
    amount unchanged.
    """
    if month_days <= 0:
        raise ValueError("month_days must be positive")
    if employed_days <= 0 or amount_minor == 0:
        return 0
    if employed_days >= month_days:
        return amount_minor
    value = (
        Decimal(amount_minor) * Decimal(employed_days) / Decimal(month_days)
    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(value)
