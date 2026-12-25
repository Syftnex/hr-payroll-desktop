"""Landscape A4 report PDF: branded header, styled table, footer."""

from collections.abc import Sequence

from app.services.pdf_fonts import _escape, _TextEncoder, transliterate
from app.services.pdf_images import PdfImage, product_logo_image

_DEEP = (0.118, 0.039, 0.267)
_VIOLET = (0.486, 0.227, 0.929)
_LAV = (0.965, 0.953, 0.996)
_INK = (0.149, 0.055, 0.337)
_GREY = (0.42, 0.40, 0.48)
_LINE = (0.85, 0.82, 0.92)
_WHITE = (1.0, 1.0, 1.0)

_LABELS = {
    "cnic": "CNIC",
    "half_day": "Half day",
    "joining_date": "Joining date",
    "net_with_adjustments": "Net payable",
    "paid_date": "Paid date",
    "paid_status": "Paid status",
    "payment_reference": "Payment ref.",
    "run_status": "Run status",
    "salary_basis": "Salary basis",
    "unpaid_days": "Unpaid days",
}


def _label(header: str) -> str:
    key = header.removesuffix("_minor")
    return _LABELS.get(key, key.replace("_", " ").title())


def _money(minor: int, currency: str) -> str:
    sign = "-" if minor < 0 else ""
    major, cents = divmod(abs(minor), 100)
    return f"{sign}{major:,}.{cents:02d}"


def _cell(header: str, value: object, currency: str) -> str:
    if value is None or value == "":
        return "-"
    if header.endswith("_minor") and isinstance(value, int):
        return _money(value, currency)
    return str(value)


def make_report_pdf(
    *,
    company_name: str,
    title: str,
    subtitle: str,
    headers: Sequence[str],
    rows: Sequence[Sequence[object]],
    currency: str = "PKR",
    image: PdfImage | None = None,
) -> bytes:
    width, height = 842, 595
    margin = 36
    content_w = width - 2 * margin
    encoder = _TextEncoder()
    pages_ops: list[list[str]] = [[]]

    def ops() -> list[str]:
        return pages_ops[-1]

    def rect(x: float, y: float, w: float, h: float, color: tuple) -> None:
        ops().append(f"{color[0]:.3f} {color[1]:.3f} {color[2]:.3f} rg")
        ops().append(f"{x:.1f} {y:.1f} {w:.1f} {h:.1f} re f")

    def line(x1: float, y1: float, x2: float, y2: float) -> None:
        ops().append(f"{_LINE[0]:.3f} {_LINE[1]:.3f} {_LINE[2]:.3f} RG 0.6 w")
        ops().append(f"{x1:.1f} {y1:.1f} m {x2:.1f} {y2:.1f} l S")

    def fit(value: str, size: float, bold: bool, room: float) -> str:
        if encoder.width(value, size, bold) <= room:
            return value
        while value and encoder.width(value + "...", size, bold) > room:
            value = value[:-1]
        return value + "..." if value else ""

    def text(
        x: float,
        y: float,
        value: object,
        size: float = 8.5,
        bold: bool = False,
        color: tuple = _INK,
        align: str = "left",
        room: float | None = None,
    ) -> None:
        shown = str(value)
        if room is not None:
            shown = fit(shown, size, bold, room)
        if align == "right":
            x -= encoder.width(shown, size, bold)
        elif align == "center":
            x -= encoder.width(shown, size, bold) / 2
        font, token = encoder.encode(shown, bold)
        ops().append(
            f"BT /{font} {size} Tf {color[0]:.3f} {color[1]:.3f} "
            f"{color[2]:.3f} rg {x:.1f} {y:.1f} Td {token} Tj ET"
        )

    # Column widths follow content, bounded so one wide field
    # (address, bank details) cannot starve the rest.
    weights = []
    for index, header in enumerate(headers):
        longest = max(
            [len(_label(header))]
            + [len(_cell(header, row[index], currency)) for row in rows[:60]]
        )
        weights.append(min(max(longest, 7), 30))
    total_weight = sum(weights) or 1
    col_widths = [content_w * weight / total_weight for weight in weights]
    numeric = [
        header.endswith("_minor")
        or (bool(rows) and all(isinstance(row[i], int) for row in rows))
        for i, header in enumerate(headers)
    ]
    font_size = 8.5 if len(headers) <= 9 else 7.5
    row_h = 19

    def header_block(first: bool) -> float:
        top = height - margin
        logo_w = 0.0
        header_image = image if image is not None else product_logo_image()
        if first and header_image is not None:
            scale = min(132 / header_image.width, 44 / header_image.height)
            draw_w = header_image.width * scale
            draw_h = header_image.height * scale
            ops().append(
                f"q {draw_w:.2f} 0 0 {draw_h:.2f} {margin} "
                f"{top - draw_h:.2f} cm /Im1 Do Q"
            )
            logo_w = draw_w + 16
        text(
            margin + logo_w, top - 17, company_name, 14, bold=True,
            color=_DEEP, room=width - margin - logo_w - 250,
        )
        text(
            width - margin, top - 17, title.upper(), 13, bold=True,
            color=_VIOLET, align="right", room=300,
        )
        note = subtitle
        if first and any(h.endswith("_minor") for h in headers):
            note = f"{subtitle} | Amounts in {currency}"
        text(
            width - margin, top - 32, note, 8.5, color=_GREY,
            align="right", room=380,
        )
        rule_y = top - 46
        rect(margin, rule_y, content_w, 2.5, _VIOLET)
        return rule_y - 14

    def table_header(y: float) -> float:
        rect(margin, y - 24, content_w, 24, _DEEP)
        x = float(margin)
        for index, header in enumerate(headers):
            room = col_widths[index] - 12
            if numeric[index]:
                text(x + col_widths[index] - 6, y - 16, _label(header),
                     font_size, bold=True, color=_WHITE, align="right",
                     room=room)
            else:
                text(x + 6, y - 16, _label(header), font_size, bold=True,
                     color=_WHITE, room=room)
            x += col_widths[index]
        return y - 24

    y = table_header(header_block(first=True))
    if not rows:
        text(margin + 6, y - 24, "No records for the selected filters.",
             9.5, color=_GREY)
        y -= 40
    for row_index, row in enumerate(rows):
        if y - row_h < margin + 34:
            pages_ops.append([])
            y = table_header(header_block(first=False))
        if row_index % 2 == 0:
            rect(margin, y - row_h, content_w, row_h, _LAV)
        x = float(margin)
        for index, header in enumerate(headers):
            value = _cell(header, row[index], currency)
            room = col_widths[index] - 12
            if numeric[index]:
                text(x + col_widths[index] - 6, y - 13, value, font_size,
                     align="right", room=room)
            else:
                text(x + 6, y - 13, value, font_size, room=room)
            x += col_widths[index]
        y -= row_h
        line(margin, y, margin + content_w, y)

    # Totals for numeric columns, where a sum is meaningful.
    totals: list[int | None] = []
    for i in range(len(headers)):
        if numeric[i] and headers[i] != "month":
            total = 0
            for row in rows:
                cell = row[i]
                if isinstance(cell, int):
                    total += cell
            totals.append(total)
        else:
            totals.append(None)
    if rows and any(value is not None for value in totals):
        if y - 24 < margin + 34:
            pages_ops.append([])
            y = table_header(header_block(first=False))
        rect(margin, y - 24, content_w, 24, _LAV)
        line(margin, y, margin + content_w, y)
        x = float(margin)
        for index, header in enumerate(headers):
            if index == 0:
                text(x + 6, y - 16, f"Total ({len(rows)} records)",
                     font_size, bold=True, color=_DEEP,
                     room=300)
            elif totals[index] is not None:
                value = _cell(header, totals[index], currency)
                text(x + col_widths[index] - 6, y - 16, value, font_size,
                     bold=True, color=_DEEP, align="right",
                     room=col_widths[index] - 12)
            x += col_widths[index]
        y -= 24

    page_count = len(pages_ops)
    for page_index in range(page_count):
        saved = pages_ops[-1]
        pages_ops[-1] = pages_ops[page_index]
        line(margin, margin + 20, width - margin, margin + 20)
        text(margin, margin + 7, "Powered by Syftnex", 8, bold=True,
             color=_VIOLET)
        text(width - margin, margin + 7,
             f"HR Payroll - Page {page_index + 1} of {page_count}",
             8, color=_GREY, align="right")
        pages_ops[-1] = saved

    header_image = image if image is not None else product_logo_image()
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    bold_id = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"
    )
    image_id = 0
    if header_image is not None:
        image_id = add(
            (
                f"<< /Type /XObject /Subtype /Image "
                f"/Width {header_image.width} /Height {header_image.height} "
                f"/ColorSpace {header_image.color_space} "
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
        xobject = f" /XObject << /Im1 {image_id} 0 R >>" if image_id else ""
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
    assert add(
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()
    ) == pages_id
    safe_title = _escape(transliterate(f"{company_name} - {title}"))
    catalog_id = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    info_id = add(
        f"<< /Title ({safe_title}) /Creator (HR Payroll by Syftnex) >>".encode()
    )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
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
