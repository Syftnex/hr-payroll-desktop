"""Report PDF layout and the Windows timezone database."""

from zoneinfo import ZoneInfo

from app.services.pdf import make_report_pdf


def test_tzdata_package_provides_iana_zones() -> None:
    # Windows ships no IANA database; the bundled tzdata package is
    # what makes ZoneInfo work there (setup step 3 regression).
    import tzdata  # noqa: F401

    assert ZoneInfo("Asia/Karachi").key == "Asia/Karachi"


def test_report_pdf_is_a_styled_table() -> None:
    pdf = make_report_pdf(
        company_name="Northwind Traders",
        title="Monthly Payroll Register",
        subtitle="1 record(s) | Month: 2026-12",
        headers=["month", "code", "name", "net_minor"],
        rows=[["2026-12", "EMP-001", "Sarah Khan", 15000000]],
        currency="PKR",
    )
    assert pdf.startswith(b"%PDF-1.4")
    assert b"Northwind Traders" in pdf
    assert b"MONTHLY PAYROLL REGISTER" in pdf
    assert b"150,000.00" in pdf
    assert b"Amounts in PKR" in pdf
    assert b"Total \\(1 records\\)" in pdf
    assert b"Powered by Syftnex" in pdf
    assert b"Page 1 of 1" in pdf
    # No pipe-joined plain-text rows.
    assert b"2026-12 | EMP-001" not in pdf


def test_report_pdf_paginates_with_repeated_header() -> None:
    rows = [
        [f"EMP-{index:03d}", f"Employee {index}", index] for index in range(80)
    ]
    pdf = make_report_pdf(
        company_name="Northwind Traders",
        title="Attendance Summary",
        subtitle="80 record(s)",
        headers=["code", "name", "present"],
        rows=rows,
    )
    assert pdf.count(b"/Type /Page ") >= 2
    assert b"Page 2 of" in pdf
