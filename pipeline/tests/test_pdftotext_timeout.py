"""A pdftotext that hangs is stopped, so it cannot hold a processing worker.

Puts a stand-in pdftotext that sleeps first on PATH, then checks that the
reader gives up after its time limit with a clear error.

Run: .venv/bin/python -m pipeline.tests.test_pdftotext_timeout
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline import smart_parser_two_pass  # noqa: E402


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="cbc-pdftotext-") as folder:
        fake = Path(folder) / "pdftotext"
        fake.write_text("#!/bin/sh\nsleep 30\n")
        fake.chmod(0o755)
        original_path = os.environ["PATH"]
        original_limit = smart_parser_two_pass.PDFTOTEXT_TIMEOUT_SECONDS
        os.environ["PATH"] = f"{folder}{os.pathsep}{original_path}"
        smart_parser_two_pass.PDFTOTEXT_TIMEOUT_SECONDS = 1
        started = time.monotonic()
        try:
            smart_parser_two_pass.get_pdf_text_pdftotext(str(Path(folder) / "any.pdf"))
            error = ""
        except RuntimeError as exc:
            error = str(exc)
        finally:
            os.environ["PATH"] = original_path
            smart_parser_two_pass.PDFTOTEXT_TIMEOUT_SECONDS = original_limit
        elapsed = time.monotonic() - started

    ok = "longer than 1 s" in error and elapsed < 10
    print(f"  {'PASS' if ok else 'FAIL'}  a hanging pdftotext is stopped after its limit "
          f"({elapsed:.1f} s, error: {error or 'none'})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
