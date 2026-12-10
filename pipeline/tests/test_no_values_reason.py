"""A document that gives no values tells the user why.

Pure: builds the parser's telemetry events by hand. The cases mirror real
files: anonymised reports with an OCR layer, a consultant's report whose
certificates are pictures, a report without lab certificates, and a lab
report whose tables were not read.

    .venv/bin/python -m pipeline.tests.test_no_values_reason
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.services.pipeline import (  # noqa: E402
    NO_VALUES_NOT_A_LAB_REPORT,
    NO_VALUES_SCANNED,
    NO_VALUES_UNREADABLE,
    no_values_message,
)


def events(lab_format: str, pages: int, ocr: int = 0, images: int = 0) -> list[dict]:
    out = [{"stage": "pdf_read", "metadata": {"page_count": pages}}]
    if ocr or images:
        out.append({"stage": "scan_check", "metadata": {
            "ocr_pages": list(range(1, ocr + 1)),
            "image_pages": list(range(pages - images + 1, pages + 1)),
        }})
    out.append({"stage": "format_detection", "metadata": {"format": lab_format}})
    return out


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    check(no_values_message(events("invalid", 7, ocr=7)) == NO_VALUES_SCANNED,
          "an anonymised report with an OCR layer is a scan")
    check(no_values_message(events("unknown", 45, ocr=45)) == NO_VALUES_SCANNED,
          "OCR pages make it a scan even when some text was read")
    check(no_values_message(events("invalid", 3)) == NO_VALUES_SCANNED,
          "a PDF with hardly any text is a scan")
    check(no_values_message(events("unknown", 46, images=16)) == NO_VALUES_SCANNED,
          "certificates pasted in as pictures, with no lab recognised, are a scan")
    check(no_values_message(events("unknown", 20)) == NO_VALUES_NOT_A_LAB_REPORT,
          "a text report without a recognised lab is not a lab report")
    check(no_values_message(events("aquon", 12, images=2)) == NO_VALUES_UNREADABLE,
          "a recognised lab report with a few maps is unreadable, not a scan")
    check(no_values_message(events("synlab", 10, images=5)) == NO_VALUES_SCANNED,
          "a recognised lab report that is half images is a scan")
    check(no_values_message([]) == NO_VALUES_NOT_A_LAB_REPORT,
          "without telemetry the reason is the general one")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
