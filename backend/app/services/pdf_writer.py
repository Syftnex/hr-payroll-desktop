"""Minimal multi-page text PDF writer."""

from app.services.pdf_fonts import (
    _escape,
    _TextEncoder,
    transliterate,
)
from app.services.pdf_images import PdfImage


def make_pdf(
    title: str,
    lines: list[str],
    *,
    landscape: bool = False,
    image: PdfImage | None = None,
) -> bytes:
    width, height = (842, 595) if landscape else (595, 842)
    max_chars = 130 if landscape else 95
    per_page = 38 if landscape else 52
    wrapped = [str(line)[:max_chars] for line in lines]
    encoder = _TextEncoder()
    pages = [
        wrapped[i : i + per_page] for i in range(0, max(len(wrapped), 1), per_page)
    ] or [[]]

    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # 1-based object number

    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    image_id = 0
    if image is not None:
        image_id = add(
            (
                f"<< /Type /XObject /Subtype /Image /Width {image.width} "
                f"/Height {image.height} /ColorSpace {image.color_space} "
                f"/BitsPerComponent 8 /Filter {image.filter_name} "
                f"/Length {len(image.data)} >>\nstream\n"
            ).encode()
            + image.data
            + b"\nendstream"
        )
    page_ids: list[int] = []
    content_ids: list[int] = []
    for page_index, page_lines in enumerate(pages):
        stream_lines: list[str] = []
        text_top = height - 50
        if image is not None and page_index == 0:
            # Logo top-right, max 140x64 pt, aspect preserved; text below it.
            scale = min(140 / image.width, 64 / image.height)
            draw_w, draw_h = image.width * scale, image.height * scale
            x = width - 40 - draw_w
            y = height - 40 - draw_h
            stream_lines.append(
                f"q {draw_w:.2f} 0 0 {draw_h:.2f} {x:.2f} {y:.2f} cm /Im1 Do Q"
            )
            text_top = int(y) - 24
        stream_lines.append(f"BT 40 {text_top} Td 14 TL")
        for idx, line in enumerate(page_lines):
            if idx:
                stream_lines.append("T*")
            font_name, token = encoder.encode(line)
            stream_lines.append(f"/{font_name} 10 Tf {token} Tj")
        stream_lines.append("ET")
        stream = "\n".join(stream_lines).encode("latin-1")
        content_ids.append(
            add(
                f"<< /Length {len(stream)} >>\nstream\n".encode()
                + stream
                + b"\nendstream"
            )
        )
        page_ids.append(0)  # placeholder, filled below
    embedded = encoder.font_objects(add)
    font_resources = f"/F1 {font_id} 0 R" + "".join(
        f" /{name} {object_id} 0 R" for name, object_id in embedded.items()
    )
    pages_id = len(objects) + len(page_ids) + 1
    for i, content_id in enumerate(content_ids):
        xobject = f" /XObject << /Im1 {image_id} 0 R >>" if image_id else ""
        body = (
            f"<< /Type /Page /Parent {pages_id} 0 R "
            f"/MediaBox [0 0 {width} {height}] "
            f"/Contents {content_id} 0 R "
            f"/Resources << /Font << {font_resources} >>{xobject} >> >>"
        ).encode()
        page_ids[i] = add(body)
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    actual_pages_id = add(
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()
    )
    assert actual_pages_id == pages_id
    safe_title = _escape(transliterate(title))
    catalog_id = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    info_id = add(f"<< /Title ({safe_title}) >>".encode())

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
