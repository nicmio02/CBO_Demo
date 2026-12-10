"""
ai_crosscheck.py
----------------
AI checks: Gemini reads a document independently and its reading is compared
with what the deterministic parsers produced. The output is advice for an admin.
It is never written to extracted_parameters, never matched and never scored:
results must be reproducible and explainable to clients, and a model is
neither. When a check finds a real problem, a person fixes it through an
explainable path (data/rules/, a value correction, or a parser).

No database access here, so the backend (backend/app/services/ai_checks.py) and
the testing site can both use it.
"""

from __future__ import annotations

import hashlib
import json
import re
from statistics import median

from pipeline.FeatureList import REQUIRED_COLS
from pipeline.llm_config import make_client, model_lite
from pipeline.matcher import (
    ALL_RAW_BINS, ALL_RAW_CUM_BINS, ALL_RAW_CUM_BINS_MD, _is_llm_skip, _try_alias_match,
)
from pipeline.matcher_config import DERIVED_ONLY_CANONICALS

# parser_route labels (smart_parser_two_pass) that mean a certificate yielded no
# rows, mapped to the check reason they give.
FLAGGED_ROUTES = {
    "unknown_format_flagged": "unknown_format",
    "deterministic_error_flagged": "parser_error",
    "deterministic_empty_flagged": "parser_empty",
}

# Values closer than this (relative) count as the same reading.
REL_TOLERANCE = 0.01
MAX_EXAMPLES = 50


class AICheckError(RuntimeError):
    """A Gemini call for a check failed or returned nothing usable."""


# ── When to check ─────────────────────────────────────────────────────────

def unknown_names(parameter_names) -> list[str]:
    """Names neither the alias table nor the skip list knows (reported as
    no_match by the matcher)."""
    out = set()
    for name in parameter_names:
        name = str(name or "").strip()
        if name and _try_alias_match(name) is None and not _is_llm_skip(name):
            out.add(name)
    return sorted(out)


def layout_fingerprint(fmt: str, parameter_names) -> str:
    """Identifies "this format with this set of unknown names". A document whose
    format and unknown names were all seen before gives a known fingerprint, so
    only something new in a format triggers a check."""
    names = "\n".join(n.lower() for n in unknown_names(parameter_names))
    return hashlib.sha256(f"{fmt}\n{names}".encode()).hexdigest()[:16]


def crosscheck_reasons(
    parser_routes: list[str],
    rows: list[dict],
    *,
    fingerprint_is_new: bool,
    min_params_per_sample: int = 5,
) -> list[str]:
    """Why this document should get an AI check; empty when it needn't.

    `rows` are the extracted rows (sample_id, parameter, value, unit).
    """
    reasons = []
    for route in parser_routes:
        reason = FLAGGED_ROUTES.get(route)
        if reason and reason not in reasons:
            reasons.append(reason)

    if rows:
        per_sample: dict[str, set] = {}
        for row in rows:
            alias = _try_alias_match(str(row.get("parameter", "")))
            if alias is not None:
                per_sample.setdefault(str(row.get("sample_id", "")), set()).add(alias["canonical"])
        counts = [len(per_sample.get(str(s), set())) for s in {r.get("sample_id", "") for r in rows}]
        if counts and median(counts) < min_params_per_sample:
            reasons.append("low_yield")

    if fingerprint_is_new:
        reasons.append("new_layout")
    return reasons


# ── Comparison ────────────────────────────────────────────────────────────

_NUM_RE = re.compile(r"^\s*([<>≤≥]?)\s*(-?\d+(?:[.,]\d+)?)\s*$")


def _parse_value(value) -> tuple[str, float] | None:
    m = _NUM_RE.match(str(value if value is not None else ""))
    if not m:
        return None
    return m.group(1), float(m.group(2).replace(",", "."))


def _same_value(a, b) -> bool:
    pa, pb = _parse_value(a), _parse_value(b)
    if pa is None or pb is None:
        return str(a).strip().lower() == str(b).strip().lower()
    if pa[0] != pb[0]:
        return False
    x, y = pa[1], pb[1]
    return abs(x - y) <= REL_TOLERANCE * max(abs(x), abs(y)) or abs(x - y) < 1e-9


def _norm_sample(sample_id) -> str:
    return re.sub(r"\s+", "", str(sample_id or "")).upper()


def _index(rows: list[dict]) -> dict[tuple[str, str], dict]:
    """(sample, parameter key) -> {name, canonical, values, unit}. The key is the
    alias canonical when known, so two spellings of one parameter compare."""
    out: dict[tuple[str, str], dict] = {}
    for row in rows:
        name = str(row.get("parameter", "") or "").strip()
        if not name or _is_llm_skip(name):
            continue
        alias = _try_alias_match(name)
        canonical = alias["canonical"] if alias else None
        key = (_norm_sample(row.get("sample_id")), canonical or f"raw:{name.lower()}")
        entry = out.setdefault(key, {"name": name, "canonical": canonical,
                                     "values": [], "unit": str(row.get("unit", "") or "")})
        entry["values"].append(row.get("value"))
    return out


def _find_page(name: str, value, pages: list[str], page_numbers: list[int]) -> int | None:
    """First page whose text has both the parameter name and the value, so the
    admin can look it up in the PDF."""
    name_l = name.lower()
    value_s = str(value or "").strip()
    for number, text in zip(page_numbers, pages):
        lower = text.lower()
        if name_l in lower and (not value_s or value_s in text or value_s.replace(".", ",") in text):
            return number
    return None


def compare(
    parser_rows: list[dict],
    ai_rows: list[dict],
    pages: list[str] | None = None,
    page_numbers: list[int] | None = None,
) -> dict:
    """Compare the parser's rows with Gemini's reading of the same document.

    Categories per (sample, parameter):
      agree           both read the same value
      value_differs   both found it, with different values
      parser_missing  Gemini found a parameter we score; the parser did not
      ai_missing      the parser found it; Gemini did not (informational)
      ai_only_unknown Gemini found a name the alias table doesn't know
    """
    pages = pages or []
    page_numbers = page_numbers or list(range(1, len(pages) + 1))
    parser_idx = _index(parser_rows)
    ai_idx = _index(ai_rows)

    parser_samples = {s for s, _ in parser_idx}
    ai_samples = {s for s, _ in ai_idx}
    # One sample on each side under different ids (e.g. a lab number vs the
    # MV code): treat them as the same sample.
    if len(parser_samples) == 1 and len(ai_samples) == 1 and parser_samples != ai_samples:
        target = next(iter(parser_samples))
        ai_idx = {(target, p): v for (_, p), v in ai_idx.items()}
        ai_samples = {target}

    counts = {"agree": 0, "value_differs": 0, "parser_missing": 0,
              "ai_missing": 0, "ai_only_unknown": 0}
    examples: list[dict] = []
    for key in sorted(set(parser_idx) | set(ai_idx)):
        sample, _ = key
        p, a = parser_idx.get(key), ai_idx.get(key)
        if p and a:
            if any(_same_value(x, y) for x in p["values"] for y in a["values"]):
                counts["agree"] += 1
                continue
            kind = "value_differs"
        elif a:
            kind = "parser_missing" if a["canonical"] else "ai_only_unknown"
        else:
            kind = "ai_missing"
        counts[kind] += 1
        entry = a or p
        examples.append({
            "kind": kind,
            "sample_id": sample,
            "parameter": entry["name"],
            "canonical": entry["canonical"],
            "parser_value": ", ".join(str(v) for v in p["values"]) if p else None,
            "ai_value": ", ".join(str(v) for v in a["values"]) if a else None,
            "unit": entry["unit"],
            "page": _find_page(entry["name"], (a or p)["values"][0], pages, page_numbers),
        })

    priority = {"value_differs": 0, "parser_missing": 1, "ai_only_unknown": 2, "ai_missing": 3}
    examples.sort(key=lambda e: priority[e["kind"]])
    compared = counts["agree"] + counts["value_differs"]
    return {
        "counts": counts,
        "agreement_rate": round(counts["agree"] / compared, 3) if compared else None,
        "samples": {
            "parser": len(parser_samples),
            "ai": len(ai_samples),
            "shared": len(parser_samples & ai_samples),
        },
        "examples": examples[:MAX_EXAMPLES],
    }


def is_flagged(comparison: dict) -> bool:
    """Whether a comparison needs an admin's eye."""
    counts = comparison.get("counts", {})
    samples = comparison.get("samples", {})
    return bool(
        counts.get("value_differs")
        or counts.get("parser_missing")
        or (samples.get("ai") and not samples.get("shared"))
    )


def run_crosscheck(
    pages: list[str],
    parser_rows: list[dict],
    page_numbers: list[int] | None = None,
    api_key: str | None = None,
) -> dict:
    """Have Gemini read the pages and compare with parser_rows.

    Raises the parser_llm_fallback errors (LLMConfigError etc.) when Gemini
    can't be used. Returns the comparison plus the model and call count.
    """
    from pipeline.parsers import parser_llm_fallback as llm
    from pipeline.smart_parser_two_pass import classify_page

    page_numbers = page_numbers or list(range(1, len(pages) + 1))
    kept = [(n, t) for n, t in zip(page_numbers, pages) if classify_page(t) == "data"]
    if not kept:
        kept = list(zip(page_numbers, pages))
    numbers = [n for n, _ in kept]
    texts = [t for _, t in kept]

    ai_df, meta = llm.extract_with_llm(texts, api_key)
    ai_rows = ai_df.to_dict("records") if ai_df is not None and not ai_df.empty else []
    result = compare(parser_rows, ai_rows, texts, numbers)
    result.update({
        "model": meta.get("model_used"),
        "calls": int(meta.get("attempts") or 1),
        "ai_row_count": len(ai_rows),
        "parser_row_count": len(parser_rows),
        "truncated": bool(meta.get("truncated")),
    })
    return result


# ── Short Gemini tasks (lite model) ───────────────────────────────────────

def _generate(prompt: str, *, json_mode: bool, api_key: str | None = None) -> str:
    client = make_client(api_key)
    if client is None:
        raise AICheckError("No Gemini API key configured (set GEMINI_KEY).")
    from google.genai.types import GenerateContentConfig
    config = GenerateContentConfig(
        temperature=0.0,
        response_mime_type="application/json" if json_mode else None,
    )
    try:
        response = client.models.generate_content(model=model_lite(), contents=prompt, config=config)
    except Exception as e:
        raise AICheckError(f"Gemini call failed: {type(e).__name__}: {e}") from e
    text = (response.text or "").strip()
    if not text:
        raise AICheckError("Gemini returned an empty reply (blocked or no candidates).")
    return text


def _alias_prompt(rows: list[dict]) -> str:
    canonical_lines = "\n".join(
        f"  - {col}" for col in REQUIRED_COLS if col not in DERIVED_ONLY_CANONICALS
    )
    raw_bin_lines = "\n".join(f"  - {b}" for b in ALL_RAW_BINS)
    raw_cum_bin_lines = "\n".join(f"  - {b}" for b in ALL_RAW_CUM_BINS)
    raw_cum_bin_md_lines = "\n".join(f"  - {b}" for b in ALL_RAW_CUM_BINS_MD)
    extracted_lines = "\n".join(
        f"  {i+1}. parameter=\"{r.get('parameter', '')}\"  "
        f"value=\"{r.get('value', '')}\"  unit=\"{r.get('unit', '')}\""
        for i, r in enumerate(rows)
    )
    return f"""You are a soil science expert reviewing Dutch laboratory soil reports.

CANONICAL PARAMETER LIST:
{canonical_lines}

PARTICLE-SIZE RAW BIN NAMES (for grain-size range/differential values):
{raw_bin_lines}

CUMULATIVE PARTICLE-SIZE BIN NAMES — TOTAL DRY-WEIGHT BASIS:
{raw_cum_bin_lines}

CUMULATIVE PARTICLE-SIZE BIN NAMES — MINERAL-FRACTION BASIS (_md suffix):
{raw_cum_bin_md_lines}

PARAMETER NAMES OUR ALIAS TABLE DOES NOT KNOW:
{extracted_lines}

TASK: for each name, suggest the canonical parameter, raw bin or cumulative bin
it most likely means. A person will review each suggestion before adding it.

Rules:
- Parameters may be in Dutch or abbreviated differently across labs.
- 'bodemvoorraad' → 'totaal', 'plantbeschikbaar' → 'beschikbaar'.
- "Korrelgrootte < X" or "% < X µm" is cumulative (raw_cum_*), never a range bin.
- "Fractie X-Y µm" or "X-Y um" is a range bin (raw_range_*), never cumulative.
- If nothing fits: canonical=null.
- confidence: 0.95+ near-exact, 0.7-0.9 reasonable inference, <0.5 uncertain.
- reason: one short sentence a person can check.

Return a JSON array:
[{{"extracted": "N-totale Bodemvoorraad", "canonical": "Stikstof totaal (N-Kjeldahl)", "confidence": 0.85, "reason": "bodemvoorraad means total"}}]
"""


def suggest_aliases(rows: list[dict], api_key: str | None = None) -> list[dict]:
    """Gemini's suggested canonical name per unknown parameter name, for the
    admin to review and, if right, add to data/rules/. Never applied here."""
    if not rows:
        return []
    raw = _generate(_alias_prompt(rows), json_mode=True, api_key=api_key)
    try:
        items = json.loads(raw)
    except json.JSONDecodeError as e:
        raise AICheckError(f"Gemini returned unparseable JSON: {e}") from e
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not item.get("extracted"):
            continue
        try:
            confidence = float(item.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        out.append({
            "extracted": str(item["extracted"]),
            "canonical": item.get("canonical"),
            "confidence": round(confidence, 2),
            "reason": str(item.get("reason") or "")[:300],
        })
    return out


def summarise(stats: dict, checks: list[dict], api_key: str | None = None) -> str:
    """A short status report for the admin, written from the numbers only (no
    document text is sent)."""
    prompt = f"""You monitor a system that reads Dutch soil laboratory reports (PDF)
with deterministic parsers and scores the values. You never change results;
you report to the admin.

STATISTICS (last 24 hours, from the database):
{json.dumps(stats, indent=1, default=str)}

AI CROSS-CHECKS (Gemini read a document independently and was compared with
the parser; differences can be the parser's fault or Gemini's):
{json.dumps(checks, indent=1, default=str)}

Write a status report for the admin in English: at most 8 short bullet points.
Start with one line: overall status (OK / needs attention). Then what looks
wrong, which document or parameter, and a concrete next step (e.g. "check page
3 of document X", "add alias Y to data/rules"). Use only the numbers above; do
not invent any. Plain text, no markdown headings."""
    return _generate(prompt, json_mode=False, api_key=api_key)
