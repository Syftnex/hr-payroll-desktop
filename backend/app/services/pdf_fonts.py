"""Text encoding for PDFs: core font, embedded TrueType, transliteration."""

import os
import struct
import unicodedata
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _text_width(text: str, size: float, bold: bool = False) -> float:
    factor = 0.56 if bold else 0.52
    return len(text) * size * factor


_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
)


_BOLD_SIBLINGS = {
    "NotoSans-Regular.ttf": "NotoSans-Bold.ttf",
    "DejaVuSans.ttf": "DejaVuSans-Bold.ttf",
    "LiberationSans-Regular.ttf": "LiberationSans-Bold.ttf",
    "arial.ttf": "arialbd.ttf",
    "segoeui.ttf": "segoeuib.ttf",
    "Arial.ttf": "Arial Bold.ttf",
    "NotoSansArabic-Regular.ttf": "NotoSansArabic-Bold.ttf",
}


class _TrueTypeFont:
    """Minimal TTF reader: cmap (format 4/12), widths, metrics."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        if len(data) < 12 or data[:4] not in (b"\x00\x01\x00\x00", b"true"):
            raise ValueError("not a TrueType font")
        num_tables = struct.unpack(">H", data[4:6])[0]
        self.tables: dict[bytes, tuple[int, int]] = {}
        for index in range(num_tables):
            offset = 12 + index * 16
            tag = data[offset : offset + 4]
            table_offset, length = struct.unpack(">II", data[offset + 8 : offset + 16])
            self.tables[tag] = (table_offset, length)
        head = self._table(b"head")
        self.units_per_em = int(struct.unpack(">H", head[18:20])[0])
        self.bbox = struct.unpack(">hhhh", head[36:44])
        hhea = self._table(b"hhea")
        self.ascent, self.descent = struct.unpack(">hh", hhea[4:8])
        self.num_h_metrics = int(struct.unpack(">H", hhea[34:36])[0])
        maxp = self._table(b"maxp")
        self.num_glyphs = struct.unpack(">H", maxp[4:6])[0]
        self._cmap = self._parse_cmap()

    def _table(self, tag: bytes) -> bytes:
        offset, length = self.tables[tag]
        return self.data[offset : offset + length]

    def _parse_cmap(self) -> dict[int, int]:
        cmap = self._table(b"cmap")
        num = struct.unpack(">H", cmap[2:4])[0]
        subtables = []
        for index in range(num):
            platform, encoding, offset = struct.unpack(
                ">HHI", cmap[4 + index * 8 : 12 + index * 8]
            )
            fmt = struct.unpack(">H", cmap[offset : offset + 2])[0]
            subtables.append((fmt, platform, encoding, offset))
        # Prefer format 12 (full Unicode), then format 4 (BMP).
        subtables.sort(key=lambda item: (item[0] != 12, item[0] != 4))
        mapping: dict[int, int] = {}
        for fmt, _platform, _encoding, offset in subtables:
            if fmt == 12:
                groups = struct.unpack(">I", cmap[offset + 12 : offset + 16])[0]
                for group in range(groups):
                    start, end, glyph = struct.unpack(
                        ">III",
                        cmap[offset + 16 + group * 12 : offset + 28 + group * 12],
                    )
                    for codepoint in range(start, min(end, start + 0x110000) + 1):
                        mapping[codepoint] = glyph + (codepoint - start)
                return mapping
            if fmt == 4:
                seg_count = struct.unpack(">H", cmap[offset + 6 : offset + 8])[0] // 2
                end_codes_at = offset + 14
                start_codes_at = end_codes_at + 2 * seg_count + 2
                deltas_at = start_codes_at + 2 * seg_count
                range_offsets_at = deltas_at + 2 * seg_count
                for seg in range(seg_count):
                    end_code = struct.unpack(
                        ">H", cmap[end_codes_at + seg * 2 : end_codes_at + seg * 2 + 2]
                    )[0]
                    start_code = struct.unpack(
                        ">H",
                        cmap[start_codes_at + seg * 2 : start_codes_at + seg * 2 + 2],
                    )[0]
                    delta = struct.unpack(
                        ">h", cmap[deltas_at + seg * 2 : deltas_at + seg * 2 + 2]
                    )[0]
                    range_offset = struct.unpack(
                        ">H",
                        cmap[
                            range_offsets_at + seg * 2 : range_offsets_at + seg * 2 + 2
                        ],
                    )[0]
                    for codepoint in range(start_code, end_code + 1):
                        if range_offset == 0:
                            glyph = (codepoint + delta) & 0xFFFF
                        else:
                            glyph_at = (
                                range_offsets_at
                                + seg * 2
                                + range_offset
                                + (codepoint - start_code) * 2
                            )
                            glyph = struct.unpack(">H", cmap[glyph_at : glyph_at + 2])[
                                0
                            ]
                            if glyph:
                                glyph = (glyph + delta) & 0xFFFF
                        if glyph:
                            mapping[codepoint] = glyph
                return mapping
        return mapping

    def glyph_id(self, codepoint: int) -> int:
        return self._cmap.get(codepoint, 0)

    def glyph_width(self, glyph: int) -> int:
        """Advance width in 1000-em units."""
        hmtx = self._table(b"hmtx")
        index = min(glyph, self.num_h_metrics - 1)
        advance = int(struct.unpack(">H", hmtx[index * 4 : index * 4 + 2])[0])
        return round(advance * 1000 / self.units_per_em)


@lru_cache(maxsize=16)
def _font_at_path(path: str) -> _TrueTypeFont | None:
    try:
        return _TrueTypeFont(Path(path).read_bytes())
    except (OSError, ValueError, struct.error, KeyError, IndexError):
        return None


def _font_candidates(bold: bool) -> list[Path]:
    candidates: list[str] = []
    configured = os.environ.get("HRPAYROLL_PDF_FONT")
    if configured:
        candidates.append(configured)
    candidates.extend(_FONT_CANDIDATES)
    paths: list[Path] = []
    for candidate in candidates:
        path = Path(candidate)
        if bold:
            sibling = _BOLD_SIBLINGS.get(path.name)
            if sibling and path.with_name(sibling).is_file():
                path = path.with_name(sibling)
        if path.is_file() and path not in paths:
            paths.append(path)
    return paths


def _font_for(text: str, bold: bool) -> _TrueTypeFont | None:
    """Best-coverage embedded font for ``text``.

    Coverage matters more than preference order: a general sans may
    lack Arabic/Urdu glyphs entirely (.notdef boxes), so candidates
    are scored by how many of the text's characters they can draw.
    """
    best: _TrueTypeFont | None = None
    best_score = -1
    chars = [char for char in text if not char.isspace()]
    for path in _font_candidates(bold):
        font = _font_at_path(str(path))
        if font is None:
            continue
        score = sum(1 for char in chars if font.glyph_id(ord(char)) != 0)
        if score > best_score:
            best, best_score = font, score
            if score == len(chars):
                break
    return best


def transliterate(text: str) -> str:
    """Latin-1-safe fallback: strip accents, replace the rest."""
    out: list[str] = []
    for char in str(text):
        if ord(char) <= 255:
            out.append(char)
            continue
        decomposed = unicodedata.normalize("NFKD", char)
        ascii_part = decomposed.encode("ascii", "ignore").decode("ascii")
        out.append(ascii_part if ascii_part else "?")
    return "".join(out)


class _TextEncoder:
    """Encodes PDF text: core Helvetica for latin-1, embedded TTF
    (Identity-H + ToUnicode) for anything beyond it when available."""

    def __init__(self) -> None:
        # resource name -> (font, {glyph: codepoint})
        self.fonts: dict[str, tuple[_TrueTypeFont, dict[int, int]]] = {}
        self._resource_by_font: dict[int, str] = {}

    @staticmethod
    def _needs_embedded(text: str) -> bool:
        return any(ord(char) > 255 for char in text)

    def _resource(self, font: _TrueTypeFont) -> str:
        key = id(font)
        if key not in self._resource_by_font:
            name = f"F{3 + len(self.fonts)}"
            self._resource_by_font[key] = name
            self.fonts[name] = (font, {})
        return self._resource_by_font[key]

    def encode(self, text: str, bold: bool = False) -> tuple[str, str]:
        """(font resource name, complete PDF string token)."""
        text = str(text)
        if self._needs_embedded(text):
            font = _font_for(text, bold)
            if font is not None:
                name = self._resource(font)
                used = self.fonts[name][1]
                glyphs = bytearray()
                for char in text:
                    glyph = font.glyph_id(ord(char))
                    used[glyph] = ord(char)
                    glyphs += struct.pack(">H", glyph)
                return name, f"<{glyphs.hex().upper()}>"
            text = transliterate(text)
        cleaned = text.encode("latin-1", "replace").decode("latin-1")
        return ("F2" if bold else "F1"), f"({_escape(cleaned)})"

    def width(self, text: str, size: float, bold: bool = False) -> float:
        text = str(text)
        if self._needs_embedded(text):
            font = _font_for(text, bold)
            if font is not None:
                units = sum(font.glyph_width(font.glyph_id(ord(char))) for char in text)
                return units * size / 1000
            text = transliterate(text)
        return _text_width(text, size, bold)

    def font_objects(self, add: Callable[[bytes], int]) -> dict[str, int]:
        """Add embedded-font objects for fonts actually used."""
        resources: dict[str, int] = {}
        for name, (font, used) in self.fonts.items():
            scale = 1000 / font.units_per_em
            bbox = " ".join(str(round(value * scale)) for value in font.bbox)
            font_file_id = add(
                (
                    f"<< /Length {len(font.data)} /Length1 {len(font.data)} >>\n"
                    "stream\n"
                ).encode()
                + font.data
                + b"\nendstream"
            )
            descriptor_id = add(
                (
                    "<< /Type /FontDescriptor /FontName /EmbeddedSans "
                    f"/Flags 4 /FontBBox [{bbox}] "
                    f"/Ascent {round(font.ascent * scale)} "
                    f"/Descent {round(font.descent * scale)} "
                    f"/CapHeight {round(font.ascent * scale)} /StemV 80 "
                    f"/FontFile2 {font_file_id} 0 R >>"
                ).encode()
            )
            widths = " ".join(
                f"{glyph} [{font.glyph_width(glyph)}]" for glyph in sorted(used)
            )
            cid_font_id = add(
                (
                    "<< /Type /Font /Subtype /CIDFontType2 "
                    "/BaseFont /EmbeddedSans "
                    "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) "
                    "/Supplement 0 >> "
                    f"/FontDescriptor {descriptor_id} 0 R /DW 1000 "
                    f"/W [{widths}] >>"
                ).encode()
            )
            entries = sorted(used.items())
            cmap_lines = [
                "/CIDInit /ProcSet findresource begin",
                "12 dict begin",
                "begincmap",
                "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) "
                "/Supplement 0 >> def",
                "/CMapName /Adobe-Identity-UCS def",
                "/CMapType 2 def",
                "1 begincodespacerange",
                "<0000> <FFFF>",
                "endcodespacerange",
            ]
            for start in range(0, len(entries), 100):
                chunk = entries[start : start + 100]
                cmap_lines.append(f"{len(chunk)} beginbfchar")
                for glyph, codepoint in chunk:
                    cmap_lines.append(
                        f"<{glyph:04X}> <{codepoint:04X}>"
                        if codepoint <= 0xFFFF
                        else f"<{glyph:04X}> <{codepoint:08X}>"
                    )
                cmap_lines.append("endbfchar")
            cmap_lines += [
                "endcmap",
                "CMapName currentdict /CMap defineresource pop",
                "end",
                "end",
            ]
            cmap_stream = "\n".join(cmap_lines).encode()
            to_unicode_id = add(
                f"<< /Length {len(cmap_stream)} >>\nstream\n".encode()
                + cmap_stream
                + b"\nendstream"
            )
            resources[name] = add(
                (
                    "<< /Type /Font /Subtype /Type0 /BaseFont /EmbeddedSans "
                    "/Encoding /Identity-H "
                    f"/DescendantFonts [{cid_font_id} 0 R] "
                    f"/ToUnicode {to_unicode_id} 0 R >>"
                ).encode()
            )
        return resources
