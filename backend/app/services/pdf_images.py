"""Logo image decoding for PDF embedding (JPEG passthrough, PNG decode)."""

import struct
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class PdfImage:
    data: bytes  # encoded stream bytes
    width: int
    height: int
    color_space: str  # /DeviceRGB or /DeviceGray
    filter_name: str  # /DCTDecode or /FlateDecode


def _jpeg_image(data: bytes) -> PdfImage | None:
    """Parse JPEG SOF marker for dimensions; embed bytes unchanged."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return None
        marker = data[pos + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = struct.unpack(">H", data[pos + 2 : pos + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):  # SOF0/1/2
            if pos + 4 + 6 > len(data):
                return None
            height, width = struct.unpack(">HH", data[pos + 5 : pos + 9])
            components = data[pos + 9]
            space = {1: "/DeviceGray", 3: "/DeviceRGB"}.get(components)
            if space is None or width == 0 or height == 0:
                return None
            if width > 4096 or height > 4096:
                return None
            return PdfImage(data, width, height, space, "/DCTDecode")
        if marker == 0xDA:  # start of scan, no SOF seen
            return None
        pos += 2 + length
    return None


def _png_image(data: bytes) -> PdfImage | None:
    """Decode a non-interlaced 8-bit PNG to raw RGB (alpha on white)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    width = height = bit_depth = color_type = interlace = None
    palette: bytes = b""
    idat = bytearray()
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        kind = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR" and len(chunk) >= 13:
            width, height = struct.unpack(">II", chunk[:8])
            bit_depth, color_type = chunk[8], chunk[9]
            interlace = chunk[12]
        elif kind == b"PLTE":
            palette = chunk
        elif kind == b"IDAT":
            idat.extend(chunk)
        elif kind == b"IEND":
            break
        pos += 12 + length
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type or -1)
    if (
        not width
        or not height
        or bit_depth != 8
        or channels is None
        or interlace != 0
        # A logo is drawn at most ~150pt wide; decoding more than
        # 1024x1024 is wasted work and a decompression risk.
        or width > 1024
        or height > 1024
        or width * height > 1_048_576
    ):
        return None
    stride = width * channels
    try:
        # Bound expansion: a small logo must not decompress unbounded.
        raw = zlib.decompressobj().decompress(bytes(idat), height * (stride + 1) + 1)
    except zlib.error:
        return None
    if len(raw) > height * (stride + 1):
        return None
    if len(raw) < height * (stride + 1):
        return None
    # Undo PNG per-row filters.
    rows: list[bytearray] = []
    prev = bytearray(stride)
    offset = 0
    for _ in range(height):
        filter_type = raw[offset]
        row = bytearray(raw[offset + 1 : offset + 1 + stride])
        offset += stride + 1
        if filter_type == 0:
            rows.append(row)
            prev = row
            continue
        if filter_type == 2:
            row = bytearray(
                (value + up) & 0xFF for value, up in zip(row, prev, strict=True)
            )
            rows.append(row)
            prev = row
            continue
        for i in range(stride):
            left = row[i - channels] if i >= channels else 0
            up = prev[i]
            up_left = prev[i - channels] if i >= channels else 0
            if filter_type == 1:
                row[i] = (row[i] + left) & 0xFF
            elif filter_type == 2:
                row[i] = (row[i] + up) & 0xFF
            elif filter_type == 3:
                row[i] = (row[i] + (left + up) // 2) & 0xFF
            elif filter_type == 4:
                p = left + up - up_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - up_left)
                predictor = (
                    left if pa <= pb and pa <= pc else up if pb <= pc else up_left
                )
                row[i] = (row[i] + predictor) & 0xFF
            elif filter_type != 0:
                return None
        rows.append(row)
        prev = row
    rgb = bytearray()
    if color_type == 2:
        for row in rows:
            rgb.extend(row)
        return PdfImage(
            zlib.compress(bytes(rgb)), width, height, "/DeviceRGB", "/FlateDecode"
        )
    if color_type == 0:
        for row in rows:
            expanded = bytearray(width * 3)
            expanded[0::3] = row
            expanded[1::3] = row
            expanded[2::3] = row
            rgb.extend(expanded)
        return PdfImage(
            zlib.compress(bytes(rgb)), width, height, "/DeviceRGB", "/FlateDecode"
        )
    for row in rows:
        for x in range(width):
            px = row[x * channels : (x + 1) * channels]
            if color_type == 0:
                rgb.extend((px[0], px[0], px[0]))
            elif color_type == 2:
                rgb.extend(px)
            elif color_type == 3:
                idx = px[0] * 3
                rgb.extend(palette[idx : idx + 3].ljust(3, b"\xff"))
            elif color_type == 4:
                alpha = px[1] / 255
                value = round(px[0] * alpha + 255 * (1 - alpha))
                rgb.extend((value, value, value))
            else:  # RGBA composited on white
                alpha = px[3] / 255
                rgb.extend(round(c * alpha + 255 * (1 - alpha)) for c in px[:3])
    return PdfImage(
        zlib.compress(bytes(rgb)), width, height, "/DeviceRGB", "/FlateDecode"
    )


def prepare_logo_image(data: bytes) -> PdfImage | None:
    """Best-effort logo for PDF embedding; None if unsupported/corrupt."""
    if len(data) > 4_000_000:
        return None
    try:
        return _jpeg_image(data) or _png_image(data)
    except (struct.error, IndexError, OverflowError):
        return None


@lru_cache(maxsize=1)
def product_logo_image() -> PdfImage | None:
    """The real HR Payroll lockup (rounded-square Syftnex X + wordmark).

    Bundled as a package asset so payslips show the actual SyftnexMark
    shape; never hand-draw an approximation of the mark.
    """
    asset = Path(__file__).resolve().parent.parent / "assets" / "logo-hr-payroll.png"
    try:
        return prepare_logo_image(asset.read_bytes())
    except OSError:
        return None
