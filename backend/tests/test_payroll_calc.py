import pytest

from app.services.payroll_calc import Component, calculate, unpaid_deduction


def test_basic_plus_earnings_minus_deductions():
    result = calculate(
        3_000_000,
        [
            Component("Transport", "earning", 200_000),
            Component("Advance", "deduction", 100_000),
        ],
        unpaid_days=0,
        divisor_days=30,
    )
    assert result.gross_minor == 3_200_000
    assert result.deductions_minor == 100_000
    assert result.net_minor == 3_100_000


def test_unpaid_absence_via_divisor():
    # basic 30,000.00 / 30 = 1,000.00 per day; 2 absent + 1 half = 2.5 days
    assert unpaid_deduction(3_000_000, 2.5, 30) == 250_000
    result = calculate(3_000_000, [], unpaid_days=2.5, divisor_days=30)
    assert result.net_minor == 3_000_000 - 250_000
    assert result.components[-1].name == "Unpaid absence"


def test_unpaid_rounding_half_up():
    # 100 minor / 30 * 1 = 3.333 -> 3; 15/30=0.5 -> 1 (half up, not banker's)
    assert unpaid_deduction(100, 1, 30) == 3
    assert unpaid_deduction(15, 1, 30) == 1


def test_invalid_inputs():
    with pytest.raises(ValueError):
        calculate(-1, [], 0, 30)
    with pytest.raises(ValueError):
        calculate(100, [Component("X", "bogus", 1)], 0, 30)
    with pytest.raises(ValueError):
        unpaid_deduction(100, 1, 0)
