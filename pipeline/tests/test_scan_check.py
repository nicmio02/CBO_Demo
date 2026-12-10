"""OCR text layers are left unread; scanned pages without text are reported.

Builds a small PDF with a native page, a page whose text is invisible (as an
OCR layer is) and a page holding only an image.

Run: .venv/bin/python -m pipeline.tests.test_scan_check
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pymupdf

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.scan_check import blank_pages, check_pdf  # noqa: E402

LINE = "Organische stof   % (m/m) ds   4,6   2,4   3,0"


def _build(path: Path) -> None:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), LINE)
    doc.new_page().insert_text((72, 72), LINE, render_mode=3)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pix.clear_with(200)
    doc.new_page().insert_image(pymupdf.Rect(72, 72, 300, 300), pixmap=pix)
    doc.save(path)


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "mixed.pdf"
        _build(path)
        report = check_pdf(str(path))

    check(report.ocr_pages == [2], f"the invisible-text page is an OCR page ({report.ocr_pages})")
    check(report.image_pages == [3], f"the image-only page is reported ({report.image_pages})")
    check("2" in report.message() and "original PDF" in report.message(),
          "the message names the OCR page and asks for the original")
    check(blank_pages(["a", "b", "c"], [2]) == ["a", "", "c"], "OCR pages are blanked in place")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
