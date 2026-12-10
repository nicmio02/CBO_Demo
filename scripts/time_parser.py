"""Time PDF extraction with the current parser.

Usage:
    python scripts/time_parser.py C:\path\to\report.pdf

The script intentionally does not write to the database. It only calls
process_generic_report and reports elapsed time plus extraction size.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.smart_parser_two_pass import process_generic_report  # noqa: E402


def run_once(pdf_path: Path, api_key: str | None) -> dict:
    start = time.perf_counter()
    df = process_generic_report(str(pdf_path), api_key=api_key)
    elapsed = time.perf_counter() - start

    if not df.empty and "sample_id" in df.columns:
        sample_ids = sorted(str(value) for value in df["sample_id"].dropna().unique())
    else:
        sample_ids = []

    return {
        "seconds": round(elapsed, 2),
        "rows": int(len(df)),
        "samples": len(sample_ids),
        "sample_ids": sample_ids,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark CBC PDF parser extraction time.")
    parser.add_argument("pdf", help="Path to the PDF file to parse.")
    parser.add_argument("--runs", type=int, default=1, help="Number of benchmark runs.")
    parser.add_argument("--api-key", default=None, help="Optional Gemini API key override.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args()

    pdf_path = Path(args.pdf).expanduser().resolve()
    if not pdf_path.exists():
        raise SystemExit(f"PDF not found: {pdf_path}")

    runs = max(1, args.runs)
    results = [run_once(pdf_path, args.api_key) for _ in range(runs)]
    seconds = [result["seconds"] for result in results]
    summary = {
        "file": str(pdf_path),
        "runs": runs,
        "seconds": results[-1]["seconds"],
        "median_seconds": round(statistics.median(seconds), 2),
        "min_seconds": round(min(seconds), 2),
        "max_seconds": round(max(seconds), 2),
        "rows": results[-1]["rows"],
        "samples": results[-1]["samples"],
        "sample_ids": results[-1]["sample_ids"],
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print("TIMING_RESULT")
        for key, value in summary.items():
            print(f"{key}={value}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
