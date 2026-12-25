"""A4 payslip PDF layout."""

from collections.abc import Sequence
from dataclasses import dataclass

from app.services.pdf_fonts import (
    _escape,
    _TextEncoder,
    transliterate,
)
from app.services.pdf_images import (
    PdfImage,
    product_logo_image,
)


@dataclass(frozen=True)
class PayslipData:
    company_name: str
    company_contact: str
    period_label: str
    employee_name: str
    employee_code: str
    department: str
    designation: str
    joining_date: str
    bank_details: str
    unpaid_days: str
    earnings: tuple[tuple[str, str], ...]  # (label, formatted amount)
    deductions: tuple[tuple[str, str], ...]
    gross: str
    total_deductions: str
    net_pay: str
    payment_label: str


_DEEP = (0.118, 0.039, 0.267)  # #1E0A44


_VIOLET = (0.486, 0.227, 0.929)  # #7C3AED


_LAV = (0.965, 0.953, 0.996)  # #F6F3FE


_INK = (0.149, 0.055, 0.337)


_GREY = (0.42, 0.40, 0.48)


_LINE = (0.85, 0.82, 0.92)


_WHITE = (1.0, 1.0, 1.0)


def make_payslip_pdf(data: PayslipData, image: PdfImage | None = None) -> bytes:
    """Professional A4 payslip: header, details card, tables, net band.

    Earnings/deductions paginate: with many components the tables
    continue on further pages (repeated table headers, totals and
    the net-pay band on the last page) instead of overflowing off
    the single page.
    """
    width, height = 595, 842
    margin = 42
    content_w = width - 2 * margin
    encoder = _TextEncoder()
    pages_ops: list[list[str]] = [[]]

    def ops() -> list[str]:
        return pages_ops[-1]

    def rect(
        x: float,
        y: float,
        w: float,
        h: float,
        color: tuple[float, float, float],
        stroke: tuple[float, float, float] | None = None,
    ) -> None:
        ops().append(f"{color[0]:.3f} {color[1]:.3f} {color[2]:.3f} rg")
        if stroke:
            ops().append(f"{stroke[0]:.3f} {stroke[1]:.3f} {stroke[2]:.3f} RG 0.7 w")
            ops().append(f"{x:.1f} {y:.1f} {w:.1f} {h:.1f} re B")
        else:
            ops().append(f"{x:.1f} {y:.1f} {w:.1f} {h:.1f} re f")

    def line(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        color: tuple[float, float, float] = _LINE,
        w: float = 0.7,
    ) -> None:
        ops().append(f"{color[0]:.3f} {color[1]:.3f} {color[2]:.3f} RG {w} w")
        ops().append(f"{x1:.1f} {y1:.1f} m {x2:.1f} {y2:.1f} l S")

    def text(
        x: float,
        y: float,
        value: object,
        size: float = 10,
        bold: bool = False,
        color: tuple[float, float, float] = _INK,
        align: str = "left",
    ) -> None:
        value = str(value)
        if align == "right":
            x -= encoder.width(value, size, bold)
        elif align == "center":
            x -= encoder.width(value, size, bold) / 2
        font, token = encoder.encode(value, bold)
        ops().append(
            f"BT /{font} {size} Tf {color[0]:.3f} {color[1]:.3f} {color[2]:.3f} rg "
            f"{x:.1f} {y:.1f} Td {token} Tj ET"
        )

    # Header: logo left, company, PAYSLIP right.
    top = height - margin
    logo_w: float = 0
    # Company logo when set, otherwise the bundled product lockup with
    # the real SyftnexMark shape (never a hand-drawn X).
    header_image = image if image is not None else product_logo_image()
    if header_image is not None:
        scale = min(150 / header_image.width, 52 / header_image.height)
        draw_w, draw_h = header_image.width * scale, header_image.height * scale
        ops().append(
            f"q {draw_w:.2f} 0 0 {draw_h:.2f} {margin} {top - draw_h:.2f} cm /Im1 Do Q"
        )
        logo_w = draw_w + 16
    else:  # asset missing: wordmark text only, no fake mark
        text(margin, top - 27, "HR Payroll", 15, bold=True, color=_DEEP)
        logo_w = encoder.width("HR Payroll", 15, True) + 18
    company_x = margin + logo_w
    text(company_x, top - 18, data.company_name[:42], 14, bold=True, color=_DEEP)
    if data.company_contact:
        contact_room = width - margin - 95 - company_x
        contact_chars = max(20, int(contact_room / (8.5 * 0.52)))
        text(
            company_x,
            top - 34,
            data.company_contact[:contact_chars],
            8.5,
            color=_GREY,
        )
    text(
        width - margin, top - 18, "PAYSLIP", 17, bold=True, color=_VIOLET, align="right"
    )
    text(width - margin, top - 34, data.period_label, 9.5, color=_GREY, align="right")
    y: float = top - 58
    rect(margin, y, content_w, 2.5, _VIOLET)
    y -= 26

    # Employee details card.
    card_h = 92
    rect(margin, y - card_h, content_w, card_h, _LAV, stroke=_LINE)
    text(margin + 16, y - 22, "Employee details", 10, bold=True, color=_VIOLET)
    fields = [
        ("Name", data.employee_name),
        ("Employee code", data.employee_code),
        ("Department", data.department or "-"),
        ("Designation", data.designation or "-"),
        ("Joining date", data.joining_date or "-"),
        ("Pay period", data.period_label),
    ]
    col_w = content_w / 3
    for idx, (label, value) in enumerate(fields):
        cx = margin + 16 + (idx % 3) * col_w
        cy = y - 44 - (idx // 3) * 30
        text(cx, cy + 12, label.upper(), 7.5, bold=True, color=_GREY)
        text(cx, cy, str(value)[:30], 10, bold=True)
    y -= card_h + 24

    # Earnings / deductions tables side by side, paginated.
    gap = 18
    table_w = (content_w - gap) / 2
    total_rows = max(len(data.earnings), len(data.deductions), 1)
    row_h = 21
    # Space the closing block needs below the tables: totals row is
    # inside the table; then net band, payment and bank lines.
    closing_h = 26 + 52 + 26 + 54

    def table(
        x: float,
        table_top: float,
        title: str,
        items: Sequence[tuple[str, str]],
        total_label: str,
        total_value: str,
        show_total: bool,
    ) -> float:
        rect(x, table_top - 26, table_w, 26, _DEEP)
        text(x + 12, table_top - 17, title, 10, bold=True, color=_WHITE)
        text(
            x + table_w - 12,
            table_top - 17,
            "Amount",
            9,
            bold=True,
            color=_WHITE,
            align="right",
        )
        ty = table_top - 26
        for i, (label, amount) in enumerate(items):
            ty -= row_h
            if i % 2 == 0:
                rect(x, ty, table_w, row_h, _LAV)
            text(x + 12, ty + 7, label[:30], 9.5)
            text(x + table_w - 12, ty + 7, amount, 9.5, align="right")
        if show_total:
            ty -= row_h + 4
            line(x, ty + row_h - 2, x + table_w, ty + row_h - 2, _VIOLET, 1.2)
            text(x + 12, ty + 7, total_label, 10, bold=True, color=_DEEP)
            text(
                x + table_w - 12,
                ty + 7,
                total_value,
                10,
                bold=True,
                color=_DEEP,
                align="right",
            )
        return ty

    def continuation_header() -> float:
        pages_ops.append([])
        text(
            margin,
            top - 18,
            data.company_name[:42],
            12,
            bold=True,
            color=_DEEP,
        )
        text(
            width - margin,
            top - 18,
            "PAYSLIP (continued)",
            12,
            bold=True,
            color=_VIOLET,
            align="right",
        )
        text(
            width - margin,
            top - 34,
            f"{data.employee_name} - {data.period_label}",
            9.5,
            color=_GREY,
            align="right",
        )
        rule_y = top - 48
        rect(margin, rule_y, content_w, 2.5, _VIOLET)
        return rule_y - 24

    index = 0
    table_top = y
    bottom = y
    while True:
        remaining = total_rows - index
        # Rows that fit with totals + closing block on this page.
        fit_with_closing = int(
            (table_top - 26 - (row_h + 4) - closing_h - (margin + 34)) // row_h
        )
        if remaining <= max(fit_with_closing, 0):
            chunk = remaining
            show_total = True
        else:
            # Fill this page (no totals), continue on the next.
            chunk = max(int((table_top - 26 - (margin + 34)) // row_h), 1)
            chunk = min(chunk, remaining)
            show_total = False
        earnings_chunk = list(data.earnings[index : index + chunk])
        deductions_chunk = list(data.deductions[index : index + chunk])
        # Pad the shorter side so both tables end at the same y.
        pad = chunk - max(len(earnings_chunk), len(deductions_chunk))
        earnings_chunk += [("", "")] * (chunk - len(earnings_chunk))
        deductions_chunk += [("", "")] * (chunk - len(deductions_chunk))
        del pad
        bottom = min(
            table(
                margin,
                table_top,
                "Earnings",
                earnings_chunk,
                "Gross pay",
                data.gross,
                show_total,
            ),
            table(
                margin + table_w + gap,
                table_top,
                "Deductions",
                deductions_chunk,
                "Total deductions",
                data.total_deductions,
                show_total,
            ),
        )
        index += chunk
        if show_total:
            break
        table_top = continuation_header()
    y = bottom - 26

    # Net pay highlighted band.
    rect(margin, y - 52, content_w, 52, _VIOLET)
    text(margin + 18, y - 33, "NET PAY", 12, bold=True, color=_WHITE)
    text(
        width - margin - 18,
        y - 35,
        data.net_pay,
        19,
        bold=True,
        color=_WHITE,
        align="right",
    )
    y -= 52 + 26
    text(margin, y, data.payment_label, 9.5, color=_GREY)
    if data.unpaid_days:
        text(width - margin, y, data.unpaid_days, 9.5, color=_GREY, align="right")
    y -= 18
    if data.bank_details:
        text(margin, y, f"Bank: {data.bank_details[:80]}", 9, color=_GREY)
        y -= 18

    # Footer on every page (page numbers once the count is known).
    page_count = len(pages_ops)
    for page_index in range(page_count):
        saved = pages_ops[-1]
        pages_ops[-1] = pages_ops[page_index]
        line(margin, margin + 22, width - margin, margin + 22)
        text(margin, margin + 8, "Powered by Syftnex", 8.5, bold=True, color=_VIOLET)
        footer_right = "HR Payroll"
        if page_count > 1:
            footer_right = f"HR Payroll - Page {page_index + 1} of {page_count}"
        text(width - margin, margin + 8, footer_right, 8.5, color=_GREY, align="right")
        pages_ops[-1] = saved

    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    bold_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    header_image_id = 0
    if header_image is not None:
        header_image_id = add(
            (
                f"<< /Type /XObject /Subtype /Image /Width {header_image.width} "
                f"/Height {header_image.height} /ColorSpace {header_image.color_space} "
                f"/BitsPerComponent 8 /Filter {header_image.filter_name} "
                f"/Length {len(header_image.data)} >>\nstream\n"
            ).encode()
            + header_image.data
            + b"\nendstream"
        )
    embedded = encoder.font_objects(add)
    font_resources = f"/F1 {font_id} 0 R /F2 {bold_id} 0 R" + "".join(
        f" /{name} {object_id} 0 R" for name, object_id in embedded.items()
    )
    content_ids = []
    for page_ops in pages_ops:
        stream = "\n".join(page_ops).encode("latin-1")
        content_ids.append(
            add(
                f"<< /Length {len(stream)} >>\nstream\n".encode()
                + stream
                + b"\nendstream"
            )
        )
    pages_id = len(objects) + len(content_ids) + 1
    page_ids = []
    for content_id in content_ids:
        xobject = (
            f" /XObject << /Im1 {header_image_id} 0 R >>" if header_image_id else ""
        )
        page_ids.append(
            add(
                (
                    f"<< /Type /Page /Parent {pages_id} 0 R "
                    f"/MediaBox [0 0 {width} {height}] "
                    f"/Contents {content_id} 0 R /Resources << /Font "
                    f"<< {font_resources} >>{xobject} >> >>"
                ).encode()
            )
        )
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    actual_pages = add(
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()
    )
    assert actual_pages == pages_id
    title = _escape(transliterate(f"Payslip {data.employee_code} {data.period_label}"))
    catalog_id = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    info_id = add(f"<< /Title ({title}) /Creator (HR Payroll by Syftnex) >>".encode())

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R "
        f"/Info {info_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode()
    return bytes(out)
