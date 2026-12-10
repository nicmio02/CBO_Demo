"""
parser_llm_fallback.py
----------------------
Gemini reads a whole report and returns raw (sample_id, parameter, value,
unit) tuples. Used only by the AI cross-check (pipeline/ai_crosscheck.py): the
rows are compared with the deterministic parsers' output and shown to an admin,
never stored as extracted values or scored. (The module name dates from when it
was an extraction fallback.)

Design principles:
  - Single LLM call with the full document (no scout/miner split)
  - Sample IDs found deterministically via regex before calling the LLM
  - Few-shot examples teach the model the exact output format
  - Minimal post-processing — matcher.py handles normalization
  - The LLM's only job: produce raw (sample_id, parameter, value, unit) tuples

Error handling:
  - LLMConfigError   : no API key configured — systemic, not retryable.
  - LLMTransientError: network/rate-limit/5xx — retried with backoff before
                        being raised.
  - LLMPermanentError: auth/bad-request, safety-blocked, or malformed/
                        truncated response — not retryable.
"""

import json
import random
import re
import time
from typing import List

import httpx
import pandas as pd
from google import genai
from google.genai import errors as genai_errors
from google.genai.types import GenerateContentConfig
from pydantic import BaseModel, ValidationError

from pipeline.llm_config import get_gemini_key, model_check, model_check_fallback
from pipeline.matcher_config import ALIAS_MAP, UNIT_CONVERSIONS

# Global client placeholder
client = None


# ── Errors ────────────────────────────────────────────────────────────────

class LLMFallbackError(Exception):
    """Base class for all LLM-fallback failures."""


class LLMConfigError(LLMFallbackError):
    """No API key configured. Not retryable."""


class LLMTransientError(LLMFallbackError):
    """Network error, rate limit, or server error — retried before being
    raised once retries are exhausted."""

    def __init__(self, message: str, attempts: int = 0, models_tried: list[str] | None = None):
        super().__init__(message)
        self.attempts = attempts
        self.models_tried = models_tried or []


class LLMPermanentError(LLMFallbackError):
    """Auth/bad-request error, safety-blocked response, or a malformed/
    truncated response. Retrying would not help."""


# ── Pydantic Model ───────────────────────────────────────────────────────

class ExtractedRow(BaseModel):
    sample_id: str = ""
    parameter: str = ""
    value: str = ""
    unit: str = ""


# ── Deterministic Sample ID Detection ────────────────────────────────────

_SAMPLE_PATTERNS = [
    # AQUON: "Monsternummer  25-105854"
    re.compile(r"Monsternummer\s+([\w-]+)", re.IGNORECASE),
    # AQUON: "Monsterpuntcode  W25VR0301_S1"
    re.compile(r"Monsterpuntcode\s+([\w-]+)", re.IGNORECASE),
    # Analytico: sample mapping "MV01 (S1)  Waterbodem"
    re.compile(r"(MV\d+)\s*\(S\d+\)\s+(?:Waterbodem|Grond|Bodem|Sediment)", re.IGNORECASE),
    # BemestingsWijzer: 7-8 digit ID at top of page
    re.compile(r"^\s*(\d{7,8})\s*$", re.MULTILINE),
    # Generic: "Monstercode : XXXXX"
    re.compile(r"Monstercode\s*:\s*([\w-]+)", re.IGNORECASE),
]


def _find_sample_ids(pages: List[str]) -> list[str]:
    """Find sample IDs from the document text using regex patterns."""
    found = []
    for page in pages:
        for pattern in _SAMPLE_PATTERNS:
            for m in pattern.finditer(page):
                sid = m.group(1).strip()
                if sid and sid not in found:
                    found.append(sid)
    return found


# ── Prompt ───────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """You are a data extraction engine for Dutch soil and sediment laboratory reports (AQUON, Eurofins Analytico, Eurofins Omegam, Eurofins Agro BemestingsWijzer, and other similar labs).

Your task: extract every measured parameter from the report as raw (sample_id, parameter, value, unit) tuples.

Rules:
- Extract the parameter name EXACTLY as written in the report. Do not translate or rename.
- For "Korrelgroottefractie" rows, build the full name from the hoedanigheid column:
  "Korrelgroottefractie < 63 um / minerale delen" (if mineral-fraction basis)
  "Korrelgroottefractie < 63 um" (if dry-soil basis)
  "Korrelgroottefractie > 2000 um" (if "diameter groter dan")
- Preserve detection limits exactly: "<0.050", "<1", "<2.0"
- Use periods for decimals (convert Dutch comma: "7,2" -> "7.2")
- Strip accreditation flags (S, S0, Q, AC) from parameter names — they are NOT part of the name.
- Strip trailing method-reference codes (e.g. "NEN 6961", "pb. 3210-1 & NEN-EN 15934", "Em: NIRS") —
  they are NOT part of the parameter name or value.
- If a single row lists multiple values across several sample columns, emit one tuple per sample,
  using the KNOWN SAMPLE IDS list below (in the same left-to-right order) to assign sample_id.
- Include the unit exactly as written: "mg/kg", "g/kg", "ug/kg", "%", "DIMSLS", "oC"
- Do NOT extract: page headers/footers, footnotes, norm references, boilerplate text,
  "som" aggregate rows, field sampling info (Deelmonster, Bemonstering OLN),
  P/Fe-ratio, temperature, per-hectare (kg/ha) advisory values.
- Do NOT invent or calculate values. Extract only what is printed.
- Each row in the output must have all four fields populated."""

_FEW_SHOT_EXAMPLES = """
Examples of correct extraction (drawn from several different lab formats — the
report you are extracting from may be a novel format not shown here, so apply
the same reasoning rather than expecting an exact layout match):

AQUON — one sample per page:

Input: "S  Droge stof                  19.6  %     Niet van toepassing"
Output: {"sample_id": "25-105854", "parameter": "Droge stof", "value": "19.6", "unit": "%"}

Input: "Q  Gloeirest                   77  %      t.o.v. drooggewicht"
Output: {"sample_id": "25-105854", "parameter": "Gloeirest", "value": "77", "unit": "%"}

Input: "Q  Korrelgroottefractie        44  %      diameter kleiner dan 63 um / minerale delen"
Output: {"sample_id": "25-105854", "parameter": "Korrelgroottefractie < 63 um / minerale delen", "value": "44", "unit": "%"}

Input: "Q  Korrelgroottefractie        22  %      diameter kleiner dan 63 um"
Output: {"sample_id": "25-105854", "parameter": "Korrelgroottefractie < 63 um", "value": "22", "unit": "%"}

Input: "Q  Korrelgroottefractie       <2.0  %     diameter groter dan 2000 um"
Output: {"sample_id": "25-105854", "parameter": "Korrelgroottefractie > 2000 um", "value": "<2.0", "unit": "%"}

Input: "S  hexachloorbenzeen           <1  ug/kg  t.o.v. drooggewicht"
Output: {"sample_id": "25-105854", "parameter": "hexachloorbenzeen", "value": "<1", "unit": "ug/kg"}

Eurofins Omegam / Analytico — multi-sample columnar matrix, one row fans out
across several sample columns (use KNOWN SAMPLE IDS in order):

Input: "Q  droge stof            %                  38,0                 54,2                 36,8"
  (KNOWN SAMPLE IDS: 8724703, 8724704, 8724705)
Output: [
  {"sample_id": "8724703", "parameter": "droge stof", "value": "38.0", "unit": "%"},
  {"sample_id": "8724704", "parameter": "droge stof", "value": "54.2", "unit": "%"},
  {"sample_id": "8724705", "parameter": "droge stof", "value": "36.8", "unit": "%"}
]

Input: "S0  Droge stof                    % (m/m)                    64,7              60,9"
  (KNOWN SAMPLE IDS: 421-001, 421-002)
Output: [
  {"sample_id": "421-001", "parameter": "Droge stof", "value": "64.7", "unit": "% (m/m)"},
  {"sample_id": "421-002", "parameter": "Droge stof", "value": "60.9", "unit": "% (m/m)"}
]

Input: "S  koper                       19  mg/kg  NEN 6961"
Output: {"sample_id": "421-001", "parameter": "koper", "value": "19", "unit": "mg/kg"}

Eurofins Agro BemestingsWijzer — key-value layout, one sample per set of pages:

Input: "Analyse   N-totale bodemvoorraad   3830   mg N/kg   Em: NIRS   Q"
Output: {"sample_id": "14777333", "parameter": "N-totale bodemvoorraad", "value": "3830", "unit": "mg N/kg"}

Input: "               Slib (<16 µm)      %                   29"
Output: {"sample_id": "14777333", "parameter": "Slib (<16 µm)", "value": "29", "unit": "%"}
"""


# Hard ceiling on the prompt. A document larger than this is truncated, which
# silently discards the rest, so the caller is told via meta["truncated"].
_MAX_PROMPT_CHARS = 400_000

# Ceiling on the response. The finish_reason handling already classifies a
# MAX_TOKENS stop as a permanent, reportable failure; without this set the call
# could instead run long and cost more than the document is worth.
_MAX_OUTPUT_TOKENS = 65_536


def _build_prompt(pages: List[str], sample_ids: list[str]) -> tuple[str, bool, int]:
    """Build the extraction prompt with full document text.

    Returns (prompt, was_truncated, original_chars).
    """
    full_text = "\n\n--- PAGE BREAK ---\n\n".join(pages)
    original_chars = len(full_text)

    # Cap at ~400K chars (well within Gemini's ~1M token window) so a single
    # very large multi-certificate PDF doesn't silently lose data — raised
    # from an earlier, much more conservative 80K cap. If this limit is hit
    # in practice, the next step would be chunking with cross-chunk dedup
    # (interacting with _deduplicate_extractions in smart_parser_two_pass.py)
    # rather than raising the constant further.
    max_chars = _MAX_PROMPT_CHARS
    truncated = original_chars > max_chars
    if truncated:
        full_text = full_text[:max_chars] + "\n\n[... TRUNCATED ...]"

    sample_list = ", ".join(sample_ids) if sample_ids else "UNKNOWN — determine from document"

    prompt = f"""{_SYSTEM_PROMPT}

{_FEW_SHOT_EXAMPLES}

KNOWN SAMPLE IDS: {sample_list}
If the report contains only one sample, use that sample_id for every row.

--- DOCUMENT START ---
{full_text}
--- DOCUMENT END ---

Extract ALL measured parameters. Return ONLY the JSON array."""

    return prompt, truncated, original_chars


# ── Value Normalization ──────────────────────────────────────────────────

def _normalize_value(val: str) -> str:
    """Dutch comma to dot, collapse whitespace around detection limit symbols."""
    v = str(val).strip()
    v = re.sub(r"<\s+", "<", v)
    v = re.sub(r">\s+", ">", v)
    v = v.replace(",", ".")
    return v


# ── Per-row sanity validation ────────────────────────────────────────────
# Reuses the canonical unit/parameter structures already maintained in
# matcher_config.py rather than introducing a second source of truth.

_KNOWN_UNITS: set[str] = {unit.lower().strip() for (_param, unit) in UNIT_CONVERSIONS.keys()} | {
    "", "%", "dimsls", "-", "oc",
}
_KNOWN_PARAM_HINTS: set[str] = {alias.lower().strip() for alias in ALIAS_MAP} | {
    info["canonical"].lower().strip() for info in ALIAS_MAP.values()
}

_VALUE_RE = re.compile(r"^[<>]?\d+(\.\d+)?$")


def _row_is_valid_value(value: str) -> bool:
    """A value must be numeric, optionally prefixed with a detection-limit
    symbol. Anything else can't be used downstream (unit conversion in
    matcher.py assumes a numeric value) and is dropped rather than flagged."""
    return bool(_VALUE_RE.match(value.strip()))


def _row_flags(parameter: str, unit: str) -> dict:
    """Flag (never drop) rows whose unit/parameter aren't recognized from the
    existing canonical structures — expected for genuinely novel formats,
    which is the entire purpose of this fallback."""
    p, u = parameter.strip().lower(), unit.strip().lower()
    unit_recognized = u in _KNOWN_UNITS
    param_recognized = p in _KNOWN_PARAM_HINTS or any(hint in p for hint in _KNOWN_PARAM_HINTS)
    confidence = 1.0
    if not unit_recognized:
        confidence -= 0.3
    if not param_recognized:
        confidence -= 0.2
    return {
        "unit_recognized": unit_recognized,
        "param_recognized": param_recognized,
        "extraction_confidence": round(max(0.0, confidence), 2),
    }


# ── Gemini call with retry + model fallback ──────────────────────────────

_MAX_ATTEMPTS = 3
_BASE_BACKOFF_S = 2.0

_BLOCKED_FINISH_REASONS = {
    "SAFETY", "RECITATION", "PROHIBITED_CONTENT", "IMAGE_SAFETY", "SPII", "BLOCKLIST",
}


def _classify_api_error(e: Exception) -> LLMFallbackError:
    """Map a raised exception to a taxonomy error (not raised here — the
    caller decides whether to retry or propagate)."""
    if isinstance(e, genai_errors.ClientError):
        if e.code == 429:
            return LLMTransientError(f"Gemini rate limited (429): {e}")
        return LLMPermanentError(f"Gemini rejected the request ({e.code}): {e}")
    if isinstance(e, genai_errors.ServerError):
        return LLMTransientError(f"Gemini server error ({e.code}): {e}")
    if isinstance(e, genai_errors.APIError):
        return LLMTransientError(f"Gemini API error ({e.code}): {e}")
    if isinstance(e, (httpx.HTTPError, ConnectionError, TimeoutError)):
        return LLMTransientError(f"Gemini network error: {e}")
    return LLMPermanentError(f"Unclassified Gemini error {type(e).__name__}: {e}")


def _check_finish_reason(response) -> None:
    """Raise LLMPermanentError if the response was blocked or truncated by
    the model — retrying would not help in either case."""
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return
    finish_reason = getattr(candidates[0], "finish_reason", None)
    reason_name = getattr(finish_reason, "name", finish_reason)
    if reason_name in _BLOCKED_FINISH_REASONS:
        raise LLMPermanentError(f"Gemini blocked the response (finish_reason={reason_name})")
    if reason_name == "MAX_TOKENS":
        raise LLMPermanentError(
            "Gemini response was truncated by max_output_tokens before "
            "completing the JSON array"
        )


def _sleep_backoff(attempt: int) -> None:
    sleep_s = _BASE_BACKOFF_S * (2 ** (attempt - 1)) + random.uniform(0, 1)
    print(f"      ⏳ Retrying in {sleep_s:.1f}s (attempt {attempt}/{_MAX_ATTEMPTS})...")
    time.sleep(sleep_s)


def _models_by_attempt() -> list[str]:
    """The check model twice, then the fallback model (see llm_config)."""
    return [model_check()] * (_MAX_ATTEMPTS - 1) + [model_check_fallback()]


def _call_gemini_with_retry(prompt: str, config: GenerateContentConfig) -> tuple[object, str, int]:
    """Call Gemini with retry/backoff on transient errors, switching to the
    fallback model on the final attempt. Returns (response, model_used, attempts).

    Raises LLMPermanentError immediately for non-retryable failures, or
    LLMTransientError once all attempts are exhausted.
    """
    models = _models_by_attempt()
    last_err: LLMFallbackError | None = None
    for attempt, model in enumerate(models, start=1):
        try:
            response = client.models.generate_content(model=model, contents=prompt, config=config)
        except Exception as e:
            classified = _classify_api_error(e)
            if isinstance(classified, LLMPermanentError):
                raise classified from e
            last_err = classified
            print(f"      ❌ Gemini call failed (attempt {attempt}/{_MAX_ATTEMPTS}, model={model}): {e}")
            if attempt < _MAX_ATTEMPTS:
                _sleep_backoff(attempt)
                continue
            raise LLMTransientError(
                f"Gemini failed after {_MAX_ATTEMPTS} attempts: {last_err}",
                attempts=_MAX_ATTEMPTS,
                models_tried=models,
            ) from last_err

        # Raises immediately (no retry) if the response was blocked or the
        # structured output got cut off by the token limit.
        _check_finish_reason(response)

        if response.text:
            return response, model, attempt

        # Empty text with no block/finish-reason issue — treat as transient.
        last_err = LLMTransientError("Gemini returned an empty response with no block/finish reason")
        print(f"      ⚠️  Empty Gemini response (attempt {attempt}/{_MAX_ATTEMPTS}, model={model})")
        if attempt < _MAX_ATTEMPTS:
            _sleep_backoff(attempt)
            continue

    raise LLMPermanentError("Gemini returned an empty response after all retry attempts.")


# ── Main Entry Point ─────────────────────────────────────────────────────

def extract_with_llm(pages: List[str], api_key: str | None = None) -> tuple[pd.DataFrame, dict]:
    """
    Read a report with a single Gemini call (with retry/model-fallback on
    transient errors). The result is for the AI cross-check only.

    Parameters
    ----------
    pages : list[str]
        Page texts of the document.
    api_key : str | None
        Gemini API key. Falls back to GEMINI_KEY / GEMINI_API_KEY.

    Returns
    -------
    (pd.DataFrame, dict)
        Long-format DataFrame (sample_id, parameter, value, unit,
        unit_recognized, param_recognized, extraction_confidence) and a
        metadata dict for telemetry: model_used, attempts, truncated,
        original_chars, prompt_chars, dropped_invalid_value_count,
        flagged_row_count, skipped_malformed_item_count.

    Raises
    ------
    LLMConfigError
        No API key configured.
    LLMTransientError
        Retries exhausted on network/rate-limit/server errors.
    LLMPermanentError
        Auth/bad-request error, safety-blocked response, or malformed/
        truncated response.
    """
    global client
    empty = pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])
    meta = {
        "model_used": None,
        "attempts": 0,
        "truncated": False,
        "original_chars": 0,
        "prompt_chars": 0,
        "dropped_invalid_value_count": 0,
        "flagged_row_count": 0,
        "skipped_malformed_item_count": 0,
    }

    # Initialize client
    if api_key:
        client = genai.Client(api_key=api_key)
    elif not client:
        env_key = get_gemini_key()
        if env_key:
            client = genai.Client(api_key=env_key)
        else:
            raise LLMConfigError(
                "No Gemini API key configured. Set GEMINI_KEY env var or pass api_key argument."
            )

    # 1. Find sample IDs deterministically
    sample_ids = _find_sample_ids(pages)
    if sample_ids:
        print(f"      Found {len(sample_ids)} sample(s) via regex: {sample_ids}")
    else:
        print("      ⚠️  No sample IDs found via regex — LLM will attempt detection.")

    # 2. Build prompt
    prompt, truncated, original_chars = _build_prompt(pages, sample_ids)
    meta["truncated"] = truncated
    meta["original_chars"] = original_chars
    meta["prompt_chars"] = len(prompt)
    if truncated:
        print(f"      ⚠️  Document text truncated from {original_chars} to {len(prompt)} chars for LLM call.")
    print(f"      📡 Calling Gemini ({len(prompt)} chars)...")

    config = GenerateContentConfig(
        temperature=0.0,
        response_mime_type="application/json",
        response_schema=list[ExtractedRow],
        # Without a ceiling a long document can run until the model stops on its
        # own; the truncation branch below already knows how to report hitting
        # this limit, it was simply never set.
        max_output_tokens=_MAX_OUTPUT_TOKENS,
    )

    # 3. Call with retry/model-fallback
    response, model_used, attempts = _call_gemini_with_retry(prompt, config)
    meta["model_used"] = model_used
    meta["attempts"] = attempts

    # 4. Parse response
    try:
        raw = json.loads(response.text.strip())
    except json.JSONDecodeError as e:
        raise LLMPermanentError(f"Failed to parse Gemini JSON response: {e}") from e

    rows: list[ExtractedRow] = []
    for item in raw:
        try:
            rows.append(ExtractedRow(**item) if isinstance(item, dict) else item)
        except ValidationError as e:
            meta["skipped_malformed_item_count"] += 1
            print(f"      ⚠️  Skipped malformed extraction item: {e}")

    if not rows:
        print("      ⚠️  Gemini returned 0 usable rows.")
        return empty, meta

    # 5. Cleanup + per-row sanity validation
    cleaned = []
    for r in rows:
        parameter = r.parameter.strip()
        value = _normalize_value(r.value)
        unit = r.unit.strip()
        if not parameter or not value:
            continue
        if not _row_is_valid_value(value):
            meta["dropped_invalid_value_count"] += 1
            continue
        flags = _row_flags(parameter, unit)
        if not (flags["unit_recognized"] and flags["param_recognized"]):
            meta["flagged_row_count"] += 1
        cleaned.append({
            "sample_id": r.sample_id.strip(),
            "parameter": parameter,
            "value": value,
            "unit": unit,
            **flags,
        })

    df = pd.DataFrame(cleaned)
    if df.empty:
        return empty, meta

    # Deduplicate (keep first occurrence)
    df = df.drop_duplicates(subset=["sample_id", "parameter", "unit"], keep="first")
    df = df.reset_index(drop=True)

    print(f"      ✅ LLM extraction: {len(df)} rows for "
          f"{df['sample_id'].nunique()} sample(s) "
          f"(model={model_used}, attempts={attempts}, "
          f"flagged={meta['flagged_row_count']}, dropped_invalid={meta['dropped_invalid_value_count']})")
    return df, meta


def test_connectivity(api_key: str | None = None) -> bool:
    """Whether Gemini answers; see llm_config.health_check for the details."""
    from pipeline.llm_config import health_check
    return health_check(api_key)["reachable"]
