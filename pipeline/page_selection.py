"""
page_selection.py
-----------------
Per-page classification and the default page selection.

When a document has no saved page selection, the backend processes only the
pages classified as "data" (see default_selected_pages). That choice changes
what gets extracted, so it lives in pipeline/ where the testing site can run
the same rule. backend/app/services/pages.py re-exports these.
"""
from __future__ import annotations

from pathlib import Path
import re

import fitz

from pipeline.smart_parser_two_pass import classify_page


_WHITESPACE_RE = re.compile(r"\s+")
_SUPPORTED_CLASSIFICATIONS = {"data", "cover", "appendix", "other"}


def _preview(text: str, limit: int = 260) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[: limit - 1].rstrip()}..."


def _classification(text: str) -> str:
    value = classify_page(text)
    if value == "chromatogram":
        return "appendix"
    return value if value in _SUPPORTED_CLASSIFICATIONS else "other"


def extract_page_metadata(pdf_path: str) -> list[dict]:
    path = Path(pdf_path).expanduser()
    pages: list[dict] = []
    with fitz.open(path) as doc:
        for index, page in enumerate(doc, start=1):
            text = page.get_text("text", sort=True)
            rect = page.rect
            pages.append(
                {
                    "page_number": index,
                    "classification": _classification(text),
                    "text_preview": _preview(text),
                    "width": float(rect.width) if rect else None,
                    "height": float(rect.height) if rect else None,
                }
            )
    return pages


def default_selected_pages(pages: list[dict]) -> list[int]:
    data_pages = [
        int(page["page_number"])
        for page in pages
        if page.get("classification") == "data"
    ]
    if data_pages:
        return data_pages
    return [int(page["page_number"]) for page in pages]
