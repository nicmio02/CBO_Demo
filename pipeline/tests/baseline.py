"""Capture extraction + matching output for the sample_data corpus as a JSON snapshot.

    python -m pipeline.tests.baseline capture  [--all] [-o FILE]
    python -m pipeline.tests.baseline diff  BEFORE  AFTER

No Gemini key is used. Extraction and matching no longer call an AI at all
(the AI only checks; see pipeline/ai_crosscheck.py); the key is still removed
so a run can never reach Gemini.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import logging
import os
import sys
import warnings
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# No key: nothing in a run may reach Gemini.
os.environ.pop("GEMINI_KEY", None)
os.environ.pop("GOOGLE_API_KEY", None)
os.environ.pop("GEMINI_API_KEY", None)
warnings.filterwarnings("ignore")

from pipeline.smart_parser_two_pass import process_generic_report  # noqa: E402
from pipeline import matcher  # noqa: E402
from pipeline.tests.corpus import files  # noqa: E402

ROUND = 6


def _quiet():
    """Parsers print progress to stdout; keep the snapshot output clean."""
    return contextlib.redirect_stdout(io.StringIO())


def capture_one(path: Path, expected_route: str) -> dict:
    entry: dict = {"file": path.name, "expected_route": expected_route}
    try:
        with _quiet():
            df = process_generic_report(str(path), api_key=None)
    except Exception as exc:                       # noqa: BLE001 - recorded, not raised
        entry["error"] = f"{type(exc).__name__}: {exc}"
        return entry

    if df is None or df.empty:
        entry["error"] = "no rows extracted"
        return entry

    routes = sorted({str(r) for r in df.get("source_format", [])})
    entry["routes"] = routes
    entry["route_matches_expected"] = expected_route in routes
    entry["extracted_row_count"] = int(len(df))

    samples: dict[str, dict] = {}
    for sid, group in df.groupby("sample_id"):
        sid = str(sid)
        rows = [
            {
                "parameter": str(r["parameter"]),
                "value": str(r["value"]),
                "unit": str(r.get("unit", "") or ""),
            }
            for _, r in group.iterrows()
        ]
        rows.sort(key=lambda r: (r["parameter"], r["unit"]))
        rec: dict = {"extracted": rows}

        match_rows = [dict(r, sample_id=sid) for r in rows]
        try:
            with _quiet():
                scored = matcher.match_parameters(match_rows, min_confidence=0.7, diagnostic=False)
            vals = scored.iloc[0].to_dict() if len(scored) else {}
            rec["scored"] = {
                k: (round(float(v), ROUND) if isinstance(v, (int, float)) else v)
                for k, v in sorted(vals.items())
                if v is not None and v != -1
            }
        except Exception as exc:                   # noqa: BLE001
            rec["match_error"] = f"{type(exc).__name__}: {exc}"
        samples[sid] = rec

    entry["samples"] = dict(sorted(samples.items()))
    entry["sample_count"] = len(samples)
    return entry


def capture(include_large: bool, out: Path) -> None:
    logging.disable(logging.CRITICAL)
    snapshot: dict = {"files": {}}
    targets = files(include_large)
    for i, (path, route) in enumerate(targets, 1):
        print(f"[{i}/{len(targets)}] {path.name}", file=sys.stderr, flush=True)
        snapshot["files"][path.name] = capture_one(path, route)

    totals = {
        "files": len(snapshot["files"]),
        "files_with_errors": sum(1 for e in snapshot["files"].values() if "error" in e),
        "route_mismatches": sum(
            1 for e in snapshot["files"].values() if e.get("route_matches_expected") is False
        ),
        "samples": sum(e.get("sample_count", 0) for e in snapshot["files"].values()),
        "extracted_rows": sum(e.get("extracted_row_count", 0) for e in snapshot["files"].values()),
        "scored_values": sum(
            len(s.get("scored", {}))
            for e in snapshot["files"].values()
            for s in e.get("samples", {}).values()
        ),
    }
    snapshot["totals"] = totals
    out.write_text(json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False))
    print(json.dumps(totals, indent=2))
    print(f"\nwrote {out}")


def _scored_pairs(snap: dict):
    for fname, entry in snap.get("files", {}).items():
        for sid, rec in entry.get("samples", {}).items():
            for param, val in rec.get("scored", {}).items():
                yield (fname, sid, param), val


def diff(before_path: Path, after_path: Path) -> int:
    before = json.loads(before_path.read_text())
    after = json.loads(after_path.read_text())

    b, a = dict(_scored_pairs(before)), dict(_scored_pairs(after))
    added, removed = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])

    print(f"{'metric':22} {'before':>12} {'after':>12}")
    for k in sorted(set(before.get("totals", {})) | set(after.get("totals", {}))):
        bv, av = before["totals"].get(k), after["totals"].get(k)
        mark = "   <-- changed" if bv != av else ""
        print(f"{k:22} {str(bv):>12} {str(av):>12}{mark}")

    print(f"\nscored values: {len(changed)} changed, {len(added)} added, {len(removed)} removed")
    for key in changed[:60]:
        fname, sid, param = key
        bv, av = b[key], a[key]
        ratio = f"  x{av / bv:.3f}" if isinstance(bv, (int, float)) and bv else ""
        print(f"  ~ {fname[:26]:26} {sid[:14]:14} {param[:34]:34} {bv} -> {av}{ratio}")
    if len(changed) > 60:
        print(f"  ... and {len(changed) - 60} more")
    for key in added[:20]:
        print(f"  + {key[0][:26]:26} {key[1][:14]:14} {key[2][:34]:34} {a[key]}")
    for key in removed[:20]:
        print(f"  - {key[0][:26]:26} {key[1][:14]:14} {key[2][:34]:34} {b[key]}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    cap = sub.add_parser("capture")
    cap.add_argument("--all", action="store_true", help="include the two very large reports")
    cap.add_argument("-o", "--out", type=Path, default=PROJECT_ROOT / "pipeline" / "tests" / "baseline.json")
    d = sub.add_parser("diff")
    d.add_argument("before", type=Path)
    d.add_argument("after", type=Path)
    args = ap.parse_args()
    if args.cmd == "capture":
        capture(args.all, args.out)
        return 0
    return diff(args.before, args.after)


if __name__ == "__main__":
    raise SystemExit(main())
