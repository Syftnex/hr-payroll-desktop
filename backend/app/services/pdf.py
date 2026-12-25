"""Minimal hand-rolled PDF writer (no reportlab in locked environment).

Produces a valid multi-page text PDF with a Helvetica core font.
Latin-1 text uses the core font; text beyond latin-1 (e.g. Urdu
names) is rendered with an embedded TrueType font when one is
available on the system (``HRPAYROLL_PDF_FONT`` or a common system
font path), with a ToUnicode map so the text stays extractable.
When no suitable font exists, non-latin characters are
transliterated where possible (accents stripped) and otherwise
replaced with "?" — documented degradation, never silent mojibake.
Note: complex-script shaping (Arabic/Urdu letter joining and RTL
order) is not performed; glyphs render in logical order.
An optional logo image (JPEG embedded as-is, PNG decoded with the
standard library) is drawn at the top of the first page (FR-CMP-001).
"""

from app.services.pdf_fonts import transliterate
from app.services.pdf_images import (
    PdfImage,
    prepare_logo_image,
    product_logo_image,
)
from app.services.pdf_payslip import PayslipData, make_payslip_pdf
from app.services.pdf_writer import make_pdf

__all__ = [
    "PdfImage",
    "PayslipData",
    "make_pdf",
    "make_payslip_pdf",
    "prepare_logo_image",
    "product_logo_image",
    "transliterate",
]
