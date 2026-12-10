"""
scan_check.py
-------------
Finds pages whose text the parsers must not read.

An OCR text layer is drawn invisibly (PDF text render mode 3) behind a page
image. Anonymisation tools that municipalities and water boards use (DataMask,
xxllnc, ZyLAB) rasterise every page and add such a layer, and its errors give
plausible but wrong values: dropped decimal commas, merged rows, values shifted
to the next sample. Native lab PDFs draw their text visibly. Those OCR pages
are therefore left unread, and the user is asked for the lab's original PDF.

A scanned page without any text layer cannot be read at all; it is only
reported, because a page of only an image may as well be a map or a photo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

import pymupdf

# A page with fewer characters than this counts as having no text.
_MIN_TEXT_CHARS = 30
_INVISIBLE = 3


@dataclass
class ScanReport:
    """1-based page numbers by kind."""
    ocr_pages: List[int] = field(default_factory=list)
    image_pages: List[int] = field(default_factory=list)

    def message(self) -> str:
        parts = []
        if self.ocr_pages:
            parts.append(
                f"Pages {_ranges(self.ocr_pages)} carry a recognised (OCR) text layer, "
                "as left by scanning or anonymisation software, and were not read "
                "because OCR errors give wrong values. Upload the lab's original PDF."
            )
        if self.image_pages:
            parts.append(
                f"Pages {_ranges(self.image_pages)} are images without text; any lab "
                "results on them could not be read."
            )
        return " ".join(parts)


def check_pdf(file_path: str) -> ScanReport:
    """Classify each page of the PDF by how its text was produced."""
    report = ScanReport()
    with pymupdf.open(file_path) as doc:
        for number, page in enumerate(doc, start=1):
            visible = invisible = 0
            for span in page.get_texttrace():
                if span["type"] == _INVISIBLE:
                    invisible += len(span["chars"])
                else:
                    visible += len(span["chars"])
            if invisible and invisible >= visible:
                report.ocr_pages.append(number)
            elif visible + invisible < _MIN_TEXT_CHARS and page.get_images():
                report.image_pages.append(number)
    return report


def blank_pages(pages: List[str], page_numbers: List[int]) -> List[str]:
    """Replace the text of the given 1-based pages with an empty string."""
    skip = set(page_numbers)
    return ["" if number in skip else text for number, text in enumerate(pages, start=1)]


def _ranges(numbers: List[int]) -> str:
    """[1, 2, 3, 7] -> '1-3, 7'."""
    out, start, prev = [], None, None
    for n in sorted(numbers):
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(f"{start}-{prev}" if prev > start else str(start))
            start = prev = n
    if start is not None:
        out.append(f"{start}-{prev}" if prev > start else str(start))
    return ", ".join(out)
