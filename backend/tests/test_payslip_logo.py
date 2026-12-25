"""Payslip header must use the real SyftnexMark lockup, never a drawn X."""

from app.services.pdf import PayslipData, make_payslip_pdf, product_logo_image


def _data() -> PayslipData:
    return PayslipData(
        company_name="Northwind Traders",
        company_contact="hr@northwind.test",
        period_label="December 2026",
        employee_name="Sarah Khan",
        employee_code="EMP-001",
        department="Operations",
        designation="Manager",
        joining_date="2024-03-01",
        bank_details="",
        unpaid_days="",
        earnings=(("Basic salary", "PKR 100,000"),),
        deductions=(),
        gross="PKR 100,000",
        total_deductions="PKR 0",
        net_pay="PKR 100,000",
        payment_label="Paid",
    )


def test_product_logo_asset_loads() -> None:
    logo = product_logo_image()
    assert logo is not None
    assert logo.width > logo.height  # lockup, not a square placeholder


def test_payslip_without_company_logo_embeds_product_lockup() -> None:
    pdf = make_payslip_pdf(_data())
    assert pdf.startswith(b"%PDF")
    assert b"/Subtype /Image" in pdf  # real logo image, not drawn lines
