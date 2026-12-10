"""
smart_parser_two_pass.py
------------------------
PDF extraction for Dutch soil laboratory reports.

Architecture:
  1. Format detection — fingerprint the PDF text to identify the lab/format
  2. Deterministic regex parser — one per known format (separate .py files)
  3. Post-processing — cleanup, dedup, validation (shared across all paths)

No AI extraction: every value comes from a deterministic parser, so every result
can be explained to a client. A certificate no parser can read yields no rows
and gets a *_flagged parser_route; the backend then has Gemini read it as a
check for the admin (pipeline/ai_crosscheck.py), whose output is never stored as
a value.

Returns a long-format DataFrame with columns:
  sample_id, parameter, value, unit

Known formats:
  - aquon          : AQUON lab reports (sequential, one sample per page)
  - synlab         : SYNLAB Analytics & Services (multi-sample columnar matrix, Q-column)
  - analytico_old  : Eurofins Analytico old format (multi-sample columnar matrix)
  - analytico_new  : Eurofins Analytico new/PoA format (columnar with method refs)
  - omegam         : Eurofins Omegam (multi-sample columnar matrix)
  - bemestingswijzer: Eurofins Agro BemestingsWijzer (key-value per sample)
"""

import os
import re
import subprocess
import time
from typing import Callable, List

import fitz  # PyMuPDF
import pandas as pd

# Deterministic parsers (one per format)
from pipeline.parsers.parser_aquon import parse_aquon
from pipeline.parsers.parser_analytico_old import parse_analytico_old
from pipeline.parsers.parser_analytico_new import parse_analytico_new, parse_analytico_envelope
from pipeline.parsers.parser_omegam import parse_omegam
from pipeline.parsers.parser_bemestingswijzer import parse_bemestingswijzer
from pipeline.parsers.parser_bemestingswijzer_standalone import parse_bemestingswijzer_standalone
from pipeline.parsers.parser_synlab import parse_synlab
from pipeline.parsers.parser_alwest import parse_alwest
from pipeline.sample_merger import get_report_role
from pipeline.scan_check import blank_pages, check_pdf

TelemetryCallback = Callable[[str, str, str, dict | None, float | None], None]

# pdftotext reads a real report in well under a second per thousand pages
# (0.3 s for the 371-page ALE4 report on a Mac), so this only stops a PDF that
# makes it hang. The caller then falls back to PyMuPDF text.
PDFTOTEXT_TIMEOUT_SECONDS = 120


def _emit(
    telemetry: TelemetryCallback | None,
    stage: str,
    event_type: str,
    label: str,
    metadata: dict | None = None,
    duration_ms: float | None = None,
) -> None:
    if not telemetry:
        return
    try:
        telemetry(stage, event_type, label, metadata or {}, duration_ms)
    except Exception:
        pass


# ── PDF Reading ──────────────────────────────────────────────────────────

def get_pdf_text_layout(file_path: str) -> List[str]:
    """Read PDF and return list of page texts (one string per page)."""
    doc = fitz.open(file_path)
    pages = []
    for i, page in enumerate(doc):
        text = page.get_text("text", sort=True)
        pages.append(text)
    return pages


def get_pdf_text_pdftotext(file_path: str) -> List[str]:
    """
    Read PDF using pdftotext -layout for accurate column positioning.

    PyMuPDF get_text(sort=True) compresses inter-column spacing, causing
    positional parsers to mis-assign sparse-row values to wrong columns.
    pdftotext -layout preserves the original PDF character positions.
    """
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", file_path, "-"],
            capture_output=True, text=True, timeout=PDFTOTEXT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        # run() has already killed the child; without the limit a PDF that
        # hangs it would hold a processing worker until the backend restarts.
        raise RuntimeError(
            f"pdftotext took longer than {PDFTOTEXT_TIMEOUT_SECONDS} s and was stopped"
        ) from exc
    if result.returncode != 0:
        raise RuntimeError(f"pdftotext failed: {result.stderr}")
    pages = result.stdout.split("\f")
    # pdftotext appends a trailing empty page after the last form feed
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    return pages


# ── Certificate Splitting ────────────────────────────────────────────────

_CERT_BOUNDARY_RE = re.compile(
    r"Certificaatnummer[/\\]Versie\s*[:\s]*([\w./-]+)",
    re.IGNORECASE,
)

def split_into_certificates(pages: List[str]) -> List[List[str]]:
    """
    Split a multi-certificate PDF into per-certificate page groups.

    Detects certificate boundaries by looking for "Certificaatnummer/Versie"
    on pages that also look like cover/header pages (not data continuation).
    Some templates repeat this cover-like header (cert number included) on
    every page instead of once — a boundary only counts when the captured
    cert-number *value* actually changes from the last one seen, so a
    repeated running header doesn't fragment a single certificate.
    For single-certificate PDFs, returns one group containing all pages.
    """
    boundary_indices = []
    last_cert_number: str | None = None
    for i, page in enumerate(pages):
        m = _CERT_BOUNDARY_RE.search(page)
        if m:
            # Only treat as boundary if this looks like a cover/header page
            # (contains project info) rather than a data page that happens
            # to repeat the cert number in a footer
            lower = page.lower()
            is_cover = any(marker in lower for marker in [
                "uw project", "uw projectnaam", "uw ordernummer",
                "hierbij ontvangt u", "analysecertificaat",
            ])
            cert_number = m.group(1)
            if (is_cover or i == 0) and cert_number != last_cert_number:
                boundary_indices.append(i)
                last_cert_number = cert_number
        elif i == 0:
            boundary_indices.append(i)

    if len(boundary_indices) <= 1:
        return [pages]

    groups: List[List[str]] = []
    for idx, start in enumerate(boundary_indices):
        end = boundary_indices[idx + 1] if idx + 1 < len(boundary_indices) else len(pages)
        groups.append(pages[start:end])

    print(f"   📑 Detected {len(groups)} certificate(s) in PDF.")
    return groups


# ── Format Detection ─────────────────────────────────────────────────────

# Columnar formats whose positional parsers need pdftotext -layout text.
_LAYOUT_TEXT_FORMATS = ("analytico_old", "analytico_new", "synlab")

def detect_format(full_text: str) -> str:
    """
    Identify the lab report format from the full PDF text.

    Returns one of:
        'aquon', 'synlab', 'analytico_old', 'analytico_new', 'omegam',
        'omegam_with_bw', 'analytico_envelope', 'bemestingswijzer', 'unknown'

    Detection order matters — envelope formats must be checked BEFORE the plain
    "bemestingswijzer" check, because envelope PDFs contain BW pages and would
    otherwise be wrongly classified as standalone BW reports.
    """
    lower = full_text.lower()

    # AQUON — unique lab identity
    if "aquon" in lower or "aquon.nl" in lower:
        return "aquon"

    # SYNLAB — unique lab identity (columnar matrix, Q-column variant of Analytico)
    if "synlab" in lower:
        return "synlab"

    # SGS Environmental Analytics took over SYNLAB's Dutch lab in 2021 and kept
    # its certificate layout. SGS also appears in other labs' reports, so the
    # layout's column header must be present too.
    if "sgs environmental analytics" in lower and re.search(
        r"Analyse\s+Eenheid\s+Q\s+\d{3}", full_text
    ):
        return "synlab"

    # AL-West B.V. (Deventer); its soil certificates are headed "Opdracht <nr>
    # Bodem", the cover of its sediment analysis reports "Opdracht <nr> Waterbodem".
    if ("al-west.nl" in lower or "al-west b.v." in lower) and re.search(
        r"Opdracht\s+\d+\s+(?:Water)?bodem", full_text, re.IGNORECASE
    ):
        return "alwest"

    # Case D — Analytico outsourcing envelope with embedded BW pages.
    # Must precede the plain "bemestingswijzer" check: the BW pages inside make
    # "bemestingswijzer in lower" True, which would otherwise fire first and skip
    # the two-hop MV-recovery logic entirely.
    # Cert-number style ("AR-ddd-dddd-dddddd-dd" vs plain numeric, e.g.
    # "2025066485/1") varies by template and isn't required to identify an
    # envelope — the Analytico identity + outsourcing marker + BW marker
    # combination is already specific enough on its own.
    if (
        ("eurofins analytico" in lower or "analytico" in lower)
        and re.search(r"Uitb\.ond\.AgroWageningen|Extern\s+onderzoek", full_text, re.IGNORECASE)
        and re.search(r"BemestingsWijzer|N-totale bodemvoorraad", full_text, re.IGNORECASE)
    ):
        return "analytico_envelope"

    # Case C — Omegam envelope with embedded BW bijlagen.
    # Same reason: the BW bijlage pages make "bemestingswijzer in lower" True.
    if (
        ("eurofins omegam" in lower or "csomegam@" in lower)
        and re.search(r"BemestingsWijzer|N-totale bodemvoorraad", full_text, re.IGNORECASE)
    ):
        return "omegam_with_bw"

    # Plain Eurofins Omegam WBO cert (no embedded BW)
    if "eurofins omegam" in lower or "csomegam@" in lower:
        return "omegam"

    # Standalone BemestingsWijzer — check before Analytico because some BW PDFs
    # mention "Analytico" in their header text
    if "bemestingswijzer" in lower:
        return "bemestingswijzer"

    # Eurofins Agro's "Bemestingsonderzoek" (the report for the phosphate
    # rules) has the same layout but never says "BemestingsWijzer". The
    # phosphate-only package has no N rows, only the lab results table.
    if "eurofins agro" in lower and (
        "n-totale bodemvoorraad" in lower
        or re.search(r"Methode\s+Resultaat\s+Eenheid\s+Methode", full_text)
    ):
        return "bemestingswijzer"

    # Eurofins Analytico — old vs new format
    if "eurofins analytico" in lower or "analytico" in lower:
        # New PoA format uses "AR-" certificate numbers. Some templates use a
        # plain numeric cert number instead (e.g. "2025066483/1") but still
        # need the layer-preserving "new" extraction path — detected by
        # layer-annotated sample descriptors like "MV01 (S1)" in the mapping
        # table, which is what actually determines whether the "(S1)" suffix
        # needs to survive extraction (required by Case D's match key).
        if re.search(r"AR-\d{3}-\d{4}-\d+", full_text) or re.search(
            r"MV\d+\s*\(S\d+\)", full_text, re.IGNORECASE
        ):
            return "analytico_new"
        return "analytico_old"

    return "unknown"


# ── Upload Validation ────────────────────────────────────────────────────

def validate_upload(full_text: str) -> tuple[str, str]:
    """
    Validate the uploaded file and return (format, warning_message).

    Returns
    -------
    format : str
        Detected format name, or 'unknown' / 'invalid'.
    warning : str
        Empty string if valid. Warning/error message if there are concerns.
    """
    if not full_text or len(full_text.strip()) < 100:
        return "invalid", (
            "The uploaded file appears to be empty or contains very little text. "
            "This may be a scanned image PDF without OCR. "
            "Please upload a text-based PDF from the laboratory."
        )

    fmt = detect_format(full_text)
    if fmt != "unknown":
        return fmt, ""

    # Not a known format — try to give helpful feedback
    lower = full_text.lower()

    # Is it a lab report from an unsupported lab?
    lab_indicators = [
        "analysecertificaat", "analyserapport", "certificate of analysis",
        "laboratory report", "test report", "rapportnummer",
        "monsternummer", "monstercode",
    ]
    if any(ind in lower for ind in lab_indicators):
        return "unknown", (
            "This appears to be a laboratory report but from an unrecognised format. "
            "Supported formats: AQUON, Eurofins Analytico, Eurofins Omegam, "
            "BemestingsWijzer, SYNLAB, SGS and AL-West. No values are extracted; "
            "the admin is alerted."
        )

    # Does it look soil-related at all?
    soil_indicators = [
        "monster", "analyse", "droge stof", "mg/kg", "bodem",
        "grond", "waterbodem", "sediment", "sample",
    ]
    if not any(ind in lower for ind in soil_indicators):
        return "invalid", (
            "This file does not appear to be a soil laboratory report. "
            "No soil analysis indicators were found (no sample references, "
            "no analytical parameters like 'Droge stof' or 'mg/kg'). "
            "Please check you have uploaded the correct PDF."
        )

    # Ambiguous — could be a valid report in an unusual format
    return "unknown", (
        "Could not determine the report format. "
        "No values are extracted; the admin is alerted."
    )


# ── Post-extraction Validation ───────────────────────────────────────────

def validate_extraction(df: pd.DataFrame, format_name: str) -> List[str]:
    """
    Check extraction results for completeness. Returns list of warnings.
    """
    warnings = []

    if df.empty:
        warnings.append(
            "⚠️  No data was extracted from this PDF. "
            "The file may be corrupted, a scanned image, or an unsupported format."
        )
        return warnings

    params_lower = set(df["parameter"].str.lower().str.strip())
    n_unique = len(params_lower)
    n_samples = df["sample_id"].nunique()

    # Every soil report should have Droge stof
    if not any("droge stof" in p for p in params_lower):
        warnings.append(
            "⚠️  No 'Droge stof' (dry matter) parameter found. "
            "This is expected in every soil analysis report."
        )

    # Minimum parameter count
    if n_unique < 3:
        warnings.append(
            f"⚠️  Only {n_unique} unique parameters extracted. "
            f"Expected at least 5–10 for a standard soil analysis."
        )

    # Zero samples somehow
    if n_samples == 0:
        warnings.append("⚠️  No sample IDs detected in the extraction.")

    return warnings


# ── Page Classification ──────────────────────────────────────────────────

_APPENDIX_MARKERS = (
    "bijlage (a)", "bijlage (b)", "bijlage (c)",
    "chromatogram tph", "chromatogram mo", "chromatogram olie",
    "opmerkingen behorende bij analysecertificaat",
    "methodeverwijzingen behorende bij analysecertificaat",
    "deelmonsterinformatie behorende bij",
)

# Element-coded units (BemestingsWijzer nutrient/agro reports): "mg N/kg",
# "mg P/100 g", "mmol Ca/l", "mmol+/kg", "kg/m3", etc. — the plain "mg/kg"
# substring check in data_indicators misses these because the element code
# (N, P, Ca, P2O5, ...) sits between the mass/molar unit and the "/".
_ELEMENT_UNIT_RE = re.compile(
    r"\b(?:mg|mmol|kg|g)\s*[A-Za-z0-9+]{0,6}\s*/\s*(?:kg|ha|l|g|m3|100\s*g)\b",
    re.IGNORECASE,
)


def classify_page(page_text: str) -> str:
    """
    Classify a page as 'data', 'cover', 'appendix', or 'other'.

    Used to filter non-data pages before sending to parsers.
    
    IMPORTANT: data indicators are checked FIRST because data pages
    can contain references to chromatograms (e.g., "Chromatogram olie (GC)")
    as parameter rows, which would falsely trigger appendix markers.
    """
    lower = page_text.lower()

    # Data pages — contain analytical values (check FIRST)
    data_indicators = [
        "mg/kg", "µg/kg", "ug/kg", "% (m/m)", "g/kg",
        "parameteromschrijving",  # Aquon
    ]
    if any(ind in lower for ind in data_indicators) or _ELEMENT_UNIT_RE.search(page_text):
        return "data"

    # Appendix / chromatogram / method reference pages
    if any(marker in lower for marker in _APPENDIX_MARKERS):
        return "appendix"
    if "chromatogram" in lower and ("sample id" in lower or "certificate no" in lower):
        return "chromatogram"

    # Cover pages
    cover_indicators = [
        "hierbij ontvangt u", "met vriendelijke groet",
        "technical manager", "analysecertificaat",
    ]
    if any(ind in lower for ind in cover_indicators):
        return "cover"

    return "other"


def filter_non_data_pages(pages: List[str]) -> List[str]:
    """Remove appendix/chromatogram/cover pages, keeping only data pages."""
    data_pages = []
    skipped = 0
    for page in pages:
        classification = classify_page(page)
        if classification == "data":
            data_pages.append(page)
        else:
            skipped += 1

    if skipped > 0:
        print(f"   📄 Filtered {skipped} non-data pages "
              f"(kept {len(data_pages)} data pages)")

    # If filtering removed everything, return original pages as fallback
    if not data_pages:
        print("   ⚠️  Page filter removed all pages — using unfiltered pages")
        return pages

    return data_pages


# ── Post-extraction Cleanup ──────────────────────────────────────────────

# Regex for known non-analytical rows that parsers sometimes extract
_JUNK_PARAM_RE = re.compile(
    r'^C\d+(-C\d+)?$'              # Chromatogram peaks: C10, C10-C12, C21-C30
    r'|^Chromatogram'              # Chromatogram references
    r'|^TPH'                       # TPH/ Mineral Oil labels
    r'|^Aantal deelmonsters$'      # Number of sub-samples
    r'|^grondsoortcode$'           # Soil type classification code
    r'|^Meettemperatuur',          # Lab measurement temperature
    re.IGNORECASE
)

_JUNK_UNITS: set[str] = {"pa", "pa*min", "n"}  # picoampere, pA×min, count


def _filter_junk_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Remove rows that are clearly not analytical results."""
    if df.empty:
        return df

    unit_junk = df["unit"].str.lower().str.strip().isin(_JUNK_UNITS)
    param_junk = df["parameter"].str.match(_JUNK_PARAM_RE, na=False)

    junk_mask = unit_junk | param_junk
    n_junk = junk_mask.sum()
    if n_junk > 0:
        print(f"   🧹 Removed {n_junk} non-analytical rows "
              f"(chromatogram/field data)")

    return df[~junk_mask].copy()


def _deduplicate_extractions(df: pd.DataFrame) -> pd.DataFrame:
    """
    Remove duplicate (sample_id, parameter) rows, keeping the first
    occurrence. This handles cases where the same parameter appears
    in multiple page chunks. Rows of different reports in one PDF (a WBO
    certificate and a BW envelope, told apart by source_format) are not
    duplicates of each other: the merge layer needs both.
    """
    if df.empty:
        return df

    before = len(df)
    subset = ["sample_id", "parameter"] + (["source_format"] if "source_format" in df.columns else [])
    df = df.drop_duplicates(subset=subset, keep="first")
    after = len(df)

    if before > after:
        print(f"   🔄 Deduplicated: {before} → {after} rows "
              f"({before - after} duplicates removed)")

    return df


# ── Trace (testing site) ─────────────────────────────────────────────────

def _trace_rows(df: pd.DataFrame | None) -> list[dict]:
    """DataFrame rows as plain dicts with NaN -> None, for a trace."""
    if df is None or not hasattr(df, "empty") or df.empty:
        return []
    return df.astype(object).where(pd.notna(df), None).to_dict(orient="records")


def _removed_rows(before: pd.DataFrame, after: pd.DataFrame) -> list[dict]:
    """Rows of `before` whose index is not in `after` (both filters keep the index)."""
    return _trace_rows(before.loc[~before.index.isin(after.index)])


# ── Main Entry Point ─────────────────────────────────────────────────────

def process_generic_report(
    file_path: str,
    api_key: str | None = None,
    telemetry: TelemetryCallback | None = None,
    selected_pages: List[int] | None = None,
    trace: dict | None = None,
) -> pd.DataFrame:
    """
    Main entry point. Extracts a long-format DataFrame from a soil report PDF.

    Parameters
    ----------
    file_path : str
        Path to the PDF file.
    api_key : str | None
        Unused: extraction no longer calls an AI. Kept so existing callers
        keep working.
    trace : dict | None
        When a dict is passed, it is filled with the row-level evidence behind
        each step (page text, certificate split, per-certificate parser output,
        rows removed by cleanup and dedup). Used by testing_site/; the backend
        never passes it. It never changes the result.

    Returns
    -------
    pd.DataFrame
        Long-format with columns: sample_id, parameter, value, unit.
    """
    print(f"\n{'='*60}")
    print(f"📂 Processing: {os.path.basename(file_path)}")
    print(f"{'='*60}")

    # 1. Read PDF
    started = time.perf_counter()
    all_pages = get_pdf_text_layout(file_path)
    # OCR text layers are not read (see pipeline/scan_check.py); blanking keeps
    # page numbers aligned with the PDF.
    scan = check_pdf(file_path)
    all_pages = blank_pages(all_pages, scan.ocr_pages)
    if scan.ocr_pages or scan.image_pages:
        print(f"   ⚠️  {scan.message()}")
        _emit(telemetry, "scan_check", "warning", "Scanned or OCR pages not read",
              {"ocr_pages": scan.ocr_pages, "image_pages": scan.image_pages,
               "message": scan.message()})
    if trace is not None:
        trace["ocr_pages"] = list(scan.ocr_pages)
        trace["image_pages"] = list(scan.image_pages)
    selected_page_numbers = sorted(
        {
            int(page)
            for page in (selected_pages or [])
            if isinstance(page, int) or str(page).isdigit()
        }
    )
    selected_page_numbers = [
        page for page in selected_page_numbers if 1 <= page <= len(all_pages)
    ]
    pages = (
        [all_pages[page - 1] for page in selected_page_numbers]
        if selected_page_numbers
        else all_pages
    )
    _emit(
        telemetry, "pdf_read", "duration", "PDF text read",
        {"page_count": len(all_pages), "selected_page_count": len(pages),
         "selected_pages": selected_page_numbers,
         "filename": os.path.basename(file_path)},
        (time.perf_counter() - started) * 1000,
    )
    if selected_page_numbers:
        print(f"   Using selected pages: {selected_page_numbers}")
    print(f"   📖 Read {len(pages)} pages")
    if trace is not None:
        trace["page_count"] = len(all_pages)
        trace["pymupdf_pages"] = list(all_pages)
        trace["selected_pages"] = list(selected_page_numbers)

    # 2. Detect format
    started = time.perf_counter()
    full_text = "\n".join(all_pages)
    fmt, warning = validate_upload(full_text)
    if fmt == "invalid" and scan.ocr_pages:
        warning = scan.message()
    _emit(
        telemetry, "format_detection", "decision", "Report format detected",
        {"format": fmt, "warning": warning, "text_characters": len(full_text)},
        (time.perf_counter() - started) * 1000,
    )

    if warning:
        print(f"   ⚠️  {warning}")
    if trace is not None:
        trace["format"] = fmt
        trace["format_warning"] = warning

    if fmt == "invalid":
        print(f"   ❌ File rejected: not a valid soil lab report.")
        return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit"])

    print(f"   🔍 Detected format: {fmt}")

    # Analytico envelopes need their cover page (monsternummer -> MV mapping)
    # for the two-hop MV-recovery in parse_analytico_envelope, regardless of
    # page selection — without it, every embedded sample is unrecoverable by
    # design (not just missing extra content). The "data pages only" default
    # selection (pipeline/page_selection.py::default_selected_pages, which
    # also drives the page-picker UI) classifies the cover page as "cover" and
    # excludes it, so force it back in whenever a narrower selection dropped it.
    if fmt == "analytico_envelope" and selected_page_numbers:
        from pipeline.parsers.parser_analytico_new import _COVER_MAP_RE
        cover_page_numbers = [
            i + 1 for i, p in enumerate(all_pages) if _COVER_MAP_RE.search(p)
        ]
        missing_cover_pages = [
            n for n in cover_page_numbers if n not in selected_page_numbers
        ]
        if missing_cover_pages:
            selected_page_numbers = sorted(set(selected_page_numbers) | set(missing_cover_pages))
            pages = [all_pages[n - 1] for n in selected_page_numbers]
            if trace is not None:
                trace["cover_pages_added"] = list(missing_cover_pages)
            print(f"   📎 Added envelope cover page(s) {missing_cover_pages} "
                  f"(required for MV-recovery, excluded by page selection)")

    # For Analytico columnar formats, re-extract text with pdftotext -layout.
    # PyMuPDF sort=True compresses column spacing, causing the positional
    # parser to mis-assign sparse-row values (e.g. laser grain-size fractions
    # present in columns 1 & 3 only) to the wrong sample column.
    # analytico_new needs this too: its sparse-row recovery assigns values to
    # the nearest column by character offset, which is only meaningful with
    # layout-preserved spacing.
    text_engine = "pymupdf"
    if fmt in _LAYOUT_TEXT_FORMATS:
        try:
            pdftotext_pages = blank_pages(get_pdf_text_pdftotext(file_path), scan.ocr_pages)
            if selected_page_numbers:
                pages = [
                    pdftotext_pages[p - 1]
                    for p in selected_page_numbers
                    if p <= len(pdftotext_pages)
                ]
            else:
                pages = pdftotext_pages
            text_engine = "pdftotext"
            print(f"   📐 Re-extracted with pdftotext -layout for column accuracy")
        except Exception as e:
            # Not a benign degradation. The positional parsers assign sparse-row
            # values to the nearest column by character offset, which only means
            # anything with layout-preserved spacing. Falling back to PyMuPDF
            # still "succeeds" but can put values in the wrong sample column, so
            # emit telemetry: a deploy missing poppler should be visible rather
            # than quietly less accurate.
            print(f"   ⚠️  pdftotext unavailable ({e}) — using PyMuPDF text. "
                  f"Sparse-row column assignment will be less reliable.")
            _emit(
                telemetry, "text_extraction", "degraded", "pdftotext unavailable",
                {"format": fmt, "error": str(e)[:200]},
            )
            if trace is not None:
                trace["text_engine_error"] = str(e)[:200]

    # 3. Split multi-certificate PDFs
    started = time.perf_counter()
    cert_groups = split_into_certificates(pages)
    if trace is not None:
        # Page numbers of the pages handed to the parsers, in order. Certificate
        # groups are contiguous slices of these.
        parser_page_numbers = selected_page_numbers or list(range(1, len(pages) + 1))
        trace["text_engine"] = text_engine
        trace["parser_pages"] = [
            {"page_number": n, "text": t} for n, t in zip(parser_page_numbers, pages)
        ]
        trace["certificates"] = []
    _emit(
        telemetry, "certificate_split", "structure", "Certificates detected",
        {"certificate_count": len(cert_groups), "page_count": len(pages),
         "pages_per_certificate": [len(g) for g in cert_groups]},
        (time.perf_counter() - started) * 1000,
    )

    # 4. Extract data — dispatch to appropriate parser
    all_results: list[pd.DataFrame] = []

    page_numbers = selected_page_numbers or list(range(1, len(pages) + 1))
    page_offset = 0
    for cert_idx, cert_pages in enumerate(cert_groups):
        cert_label = f"cert {cert_idx + 1}/{len(cert_groups)}"
        print(f"\n   📄 Processing {cert_label} ({len(cert_pages)} pages)...")
        cert_page_numbers = page_numbers[page_offset:page_offset + len(cert_pages)]
        page_offset += len(cert_pages)

        # A PDF can hold a WBO certificate stapled to a BW envelope. The whole
        # text then reads as an envelope, but the WBO certificate must go to
        # its own parser (and get layout-preserving text) or none of its
        # values are read. Only a certificate that is a different kind of report (WBO vs
        # supplement) takes its own format, so multi-certificate WBOs whose
        # later certificates lack the identifying markers are unaffected.
        cert_fmt = fmt
        if fmt == "analytico_envelope" and len(cert_groups) > 1:
            own_fmt = detect_format("\n".join(cert_pages))
            if own_fmt != "unknown" and get_report_role(own_fmt) != get_report_role(fmt):
                cert_fmt = own_fmt
                print(f"      🔀 {cert_label} is a {cert_fmt} report inside the envelope PDF")
                if cert_fmt in _LAYOUT_TEXT_FORMATS and text_engine != "pdftotext":
                    try:
                        layout_pages = blank_pages(get_pdf_text_pdftotext(file_path), scan.ocr_pages)
                        cert_pages = [layout_pages[n - 1] for n in cert_page_numbers
                                      if n <= len(layout_pages)]
                    except Exception as e:
                        print(f"      ⚠️  pdftotext unavailable ({e}) — using PyMuPDF text.")

        # Filter non-data pages (appendices, chromatograms, covers)
        started = time.perf_counter()
        data_pages = filter_non_data_pages(cert_pages)
        cert_trace: dict | None = None
        if trace is not None:
            cert_trace = {
                "certificate": cert_idx + 1,
                "pages": [
                    {"page_number": n, "classification": classify_page(t)}
                    for n, t in zip(cert_page_numbers, cert_pages)
                ],
                "page_filter_fell_back": data_pages is cert_pages,
                "format": cert_fmt,
            }
            trace["certificates"].append(cert_trace)
        _emit(
            telemetry, "page_filter", "structure", "Data pages selected",
            {"certificate": cert_idx + 1, "input_pages": len(cert_pages),
             "data_pages": len(data_pages)},
            (time.perf_counter() - started) * 1000,
        )

        # Dispatch to format-specific parser
        cert_df = None
        parser_error: str | None = None
        deterministic_attempted = cert_fmt != "unknown"
        parser_started = time.perf_counter()
        try:
            if cert_fmt == "aquon":
                cert_df = parse_aquon(data_pages)
            elif cert_fmt == "synlab":
                cert_df = parse_synlab(data_pages)
            elif cert_fmt == "alwest":
                # Reads word positions from the PDF, so OCR pages are left out here.
                cert_df = parse_alwest(
                    file_path, [n for n in cert_page_numbers if n not in scan.ocr_pages]
                )
            elif cert_fmt == "analytico_old":
                cert_df = parse_analytico_old(data_pages)
            elif cert_fmt == "analytico_envelope":
                # Needs the cover page (Bijlage A monsternummer->MV mapping) for
                # the two-hop MV recovery; filter_non_data_pages strips it out
                # as a "cover" page since it carries no analytical values.
                cert_df = parse_analytico_envelope(cert_pages)
            elif cert_fmt == "analytico_new":
                cert_df = parse_analytico_new(data_pages)
            elif cert_fmt == "omegam":
                cert_df = parse_omegam(data_pages)
            elif cert_fmt == "omegam_with_bw":
                from pipeline.parsers.parser_omegam import parse_omegam_with_bw
                # The "Uw Monsterreferenties" list that gives each BW sample its
                # merge key is on a cover page that page selection and the
                # data-page filter both drop, so read it from the whole PDF.
                cert_df = parse_omegam_with_bw(data_pages, ref_pages=all_pages)
            elif cert_fmt == "bemestingswijzer":
                cert_df = parse_bemestingswijzer(data_pages)
                if cert_df is None or cert_df.empty:
                    # Standalone BW has its own page filtering; pass all pages
                    cert_df = parse_bemestingswijzer_standalone(cert_pages)
            elif cert_fmt == "unknown":
                cert_df = None
            else:
                print(f"      ❌ No parser for format '{cert_fmt}'")
                continue
        except NotImplementedError:
            print(f"      ℹ️  Deterministic parser for '{cert_fmt}' not yet implemented.")
            cert_df = None
        except Exception as e:
            # Flagged below like an unreadable certificate, so the other
            # certificates of the document are still parsed.
            parser_error = f"{type(e).__name__}: {e}"[:300]
            print(f"      ❌ Parser for '{cert_fmt}' failed: {parser_error}")
            _emit(telemetry, "deterministic_parser", "error", "Deterministic parser failed",
                  {"certificate": cert_idx + 1, "format": cert_fmt, "error": parser_error})
            cert_df = None

        if cert_trace is not None:
            cert_trace["deterministic_attempted"] = deterministic_attempted
            cert_trace["deterministic_rows"] = _trace_rows(cert_df)
        if deterministic_attempted:
            row_count = 0 if cert_df is None or not hasattr(cert_df, "empty") or cert_df.empty else len(cert_df)
            _emit(
                telemetry, "deterministic_parser", "decision",
                "Deterministic parser attempted",
                {"certificate": cert_idx + 1, "format": cert_fmt,
                 "row_count": row_count, "successful": row_count > 0},
                (time.perf_counter() - parser_started) * 1000,
            )

        # Nothing readable: no AI fills the gap (see module docstring). The
        # route tells the backend to run an AI check for the admin.
        if cert_df is None or (hasattr(cert_df, 'empty') and cert_df.empty):
            if cert_fmt == "unknown":
                route = "unknown_format_flagged"
            elif parser_error:
                route = "deterministic_error_flagged"
            else:
                route = "deterministic_empty_flagged"
            print(f"      🚩 No rows from {cert_label} ({route}) — flagged for an AI check")
            _emit(telemetry, "parser_route", "route", route,
                  {"certificate": cert_idx + 1, "format": cert_fmt, "error": parser_error})
            if cert_trace is not None:
                cert_trace["route"] = route
                if parser_error:
                    cert_trace["parser_error"] = parser_error
            continue
        if deterministic_attempted:
            _emit(telemetry, "parser_route", "route", "deterministic_success",
                  {"certificate": cert_idx + 1, "format": cert_fmt,
                   "row_count": len(cert_df)})
            if cert_trace is not None:
                cert_trace["route"] = "deterministic_success"

        if cert_df is not None and not cert_df.empty:
            # Tag rows with source_format so the merge layer knows each sample's role.
            # "omegam_with_bw" rows are BW supplement data → tag as "bemestingswijzer".
            source_format_tag = "bemestingswijzer" if cert_fmt == "omegam_with_bw" else cert_fmt
            if "source_format" not in cert_df.columns:
                cert_df = cert_df.copy()
            cert_df["source_format"] = source_format_tag

            # Post-process
            before_cleanup = len(cert_df)
            before_cleanup_df = cert_df
            cert_df = _filter_junk_rows(cert_df)
            if cert_trace is not None:
                cert_trace["junk_removed"] = _removed_rows(before_cleanup_df, cert_df)
            _emit(
                telemetry, "post_processing", "count", "Extraction cleanup",
                {"certificate": cert_idx + 1, "input_rows": before_cleanup,
                 "output_rows": len(cert_df)},
            )
            all_results.append(cert_df)
        else:
            print(f"   ⚠️  No data extracted from {cert_label}")

    # 5. Merge all certificates
    if not all_results:
        print("\n   ⚠️  No data extracted from any certificate.")
        return pd.DataFrame(columns=["sample_id", "parameter", "value", "unit", "source_format"])

    df = pd.concat(all_results, ignore_index=True)

    # 6. Deduplicate and sort
    before_dedup = len(df)
    before_dedup_df = df
    df = _deduplicate_extractions(df)
    if trace is not None:
        trace["dedup_removed"] = _removed_rows(before_dedup_df, df)
    df = df.sort_values(["sample_id", "parameter"]).reset_index(drop=True)
    _emit(
        telemetry, "post_processing", "structure", "Final extraction structure",
        {"input_rows": before_dedup, "output_rows": len(df),
         "sample_count": int(df["sample_id"].nunique()),
         "unique_parameter_count": int(df["parameter"].nunique())},
    )

    # Remove qualifier column if present (internal use only)
    if trace is not None and "qualifier" in df.columns:
        trace["qualifiers"] = _trace_rows(
            df.loc[df["qualifier"].notna(), ["sample_id", "parameter", "qualifier"]]
        )
    if "qualifier" in df.columns:
        df = df.drop(columns=["qualifier"])

    # 7. Validate results
    warnings = validate_extraction(df, fmt)
    for w in warnings:
        print(f"   {w}")
    if trace is not None:
        trace["validation_warnings"] = list(warnings)

    n_samples = df["sample_id"].nunique()
    n_params = df["parameter"].nunique()
    print(f"\n   ✅ Extraction complete — {len(df)} rows "
          f"({n_samples} samples × {n_params} unique parameters)")

    return df


# ── Legacy Exports ───────────────────────────────────────────────────────
# These functions are preserved for backward compatibility with code
# that imports them directly from this module.

def test_connectivity(api_key: str | None = None):
    """Whether Gemini answers; see pipeline/llm_config.health_check."""
    from pipeline.llm_config import health_check
    return health_check(api_key)["reachable"]
