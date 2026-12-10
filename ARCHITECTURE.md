# Architecture & Technical Design

This document describes the architecture, data flow, domain modeling decisions, and transparency contracts of the **CBC Bagger Classification Platform**.

---

## 1. System Overview

The platform is divided into four decoupled layers:

1. **`pipeline/` (Pure Python domain engine)**: Zero database or network dependencies. Handles PDF format detection, deterministic extraction, canonical parameter matching, unit & basis conversions, multi-report sample pairing, plausibility checks, and CBC suitability scoring. Shared directly by both `backend/` and `testing_site/`.
2. **`backend/` (FastAPI + PostgreSQL)**: Authentication (JWT + multi-tenant organization roles), file deduplication, bounded worker-pool job queue (`services/job_queue.py`), REST endpoints for projects/samples/norms/analysis/admin, and background Gemini advisory cross-checks.
3. **`frontend/` (React 19 + Vite)**: Bilingual (EN/NL) dashboard with Radar, Bar, Ranking, and Distance-to-Pass charts, Score Detail & Provenance drawer, interactive What-If Norm Editor, Manual Entry form, printable HTML report generator, and multi-tenant Admin portal. Includes a `VITE_DEMO_MODE=1` static browser-only engine (`frontend/src/demo/`).
4. **`testing_site/` (Evaluation Workbench)**: Local FastAPI + React QA tool that runs `pipeline/` stage-by-stage with full diagnostic tracing and grades extraction/matching/scoring against SHA-256-keyed ground truth.

---

## 2. Processing Pipeline

```mermaid
flowchart TD
    PDF["Lab Report PDF / Excel Template"] --> Scan["Scan & OCR Check (scan_check.py)"]
    Scan --> Split["Certificate Splitter (smart_parser_two_pass.py)"]
    Split --> Detect["Format Fingerprint (8 lab layouts)"]
    Detect --> Parse["Deterministic Lab Parser"]
    Parse --> Clean["Deterministic Cleanup (units, pH, duplicates)"]
    Clean --> Raw[("extracted_parameters")]
    Raw --> Merge["Project-Level WBO + BW Merger (sample_merger.py)"]
    Merge --> Match["Canonical Alias Matcher + Unit & DS/MD Conversion (matcher.py)"]
    Match --> Scored[("scored_parameters + value_provenance")]
    Scored --> Score["On-Demand CBC Rule Engine (cbc_rules.py + CBO_rules.db)"]
    Score --> UI["Dashboard Charts, Provenance Drawer & HTML Report"]
    Parse -.->|"Flagged or daily spot check"| AI["Gemini Cross-Check (Advisory Only)"]
```

### Stage 1 — Deterministic Extraction
- `smart_parser_two_pass.py` reads PDF text (`pdftotext -layout` for columnar precision, falling back to PyMuPDF), splits bundled multi-certificate PDFs, fingerprints the lab layout, and routes each certificate to a format-specific parser in `pipeline/parsers/`.
- Scanned or OCR-layered pages are flagged by `pipeline/scan_check.py` rather than silently parsed, avoiding plausible-looking OCR digit swaps.
- Hand-entered values (via the UI form or Excel template in `pipeline/manual_input.py`) produce the exact same long-format row structure `(sample_id, parameter, value, unit, source_format)` so every downstream stage behaves identically.

### Stage 2 — Parameter Matching, Unit Conversion & Basis Normalization
- **Alias Lookup (`matcher_config.py`)**: Maps raw lab labels strictly via a versioned alias map—unknown names are recorded as `no_match` rather than guessed.
- **Unit Conversion**: Deterministic conversion factors normalize lab units to CBC target units (including oxide/molar conversions such as `mg P2O5/100 g → mg P2O5/kg` and `mmol+/kg → mg K2O/kg`).
- **Dry-Solids (`% DS`) vs Mineral-Parts (`% MD`) Basis Conversion**:
  - Dutch labs frequently report cumulative grain-size curves on a mineral-parts basis (`% MD`, excluding organic matter, calcium carbonate, and gravel `> 2 mm`), whereas many CBC suitability criteria require dry-solids (`% DS`) values.
  - When a lab does not report DS grain-size fractions directly, `matcher.py` computes the mineral fraction factor:
    $$L = 1 - \frac{\text{organic} + \text{CaCO}_3 + \text{gravel}}{100}$$
    (or uses the lab's own ratio when a fraction is reported on both bases) and converts `MD → DS` deterministically, recording the exact formula in provenance.

### Stage 3 — Automated WBO + Supplement Pairing (`sample_merger.py`)
Environmental sediment reports (*waterbodemonderzoek*, WBO) and agronomic nutrient reports (*BemestingsWijzer*, BW) are often issued by separate laboratories for the same physical sampling points. `sample_merger.py`:
- Classifies documents as `wbo` or `supplement` and extracts normalized match keys across five lab-specific conventions (Cases A–E).
- Merges unambiguous pairs so WBO measurements retain authority on overlaps while supplement measurements fill nutrient/CEC gaps.
- Surfaces ambiguous multi-document matches as explicit **pairing conflicts** that users can resolve manually via `PairingPanel.jsx`.

### Stage 4 — On-Demand Scoring & Transparency (`cbc_rules.py`)
- Scoring is computed on demand from `scored_parameters` + `data/CBO_rules.db` + optional per-user what-if norm overrides (`/api/norms`) and value corrections (`/api/samples/{id}/corrections`).
- **Coverage-aware normalization**: Missing parameters are excluded from the denominator rather than treated as failures, and every score returns `coverage = {fraction, criteria_present, criteria_total}` so low-coverage scores are never misleading.
- **Distance-to-Pass (`/api/analysis/closest`)**: Computes percentage and absolute margins from each criterion's lower/upper limits, ranking failing parameters by severity so engineers see immediately *why* a sediment batch missed a reuse target.

---

## 3. Static Demo Engine (`frontend/src/demo/`)

When built with `VITE_DEMO_MODE=1`, `frontend/src/api.js` routes all API calls to `frontend/src/demo/demoApi.js`:
- `demoRules.json` is exported directly from `data/rules/*.csv` by `scripts/build_rules_db.py --export-demo-json`.
- `demoPipelineData.json` is generated from running the real Python pipeline on `sample_data/pdfs/`.
- `scoringEngine.js` mirrors `pipeline/cbc_rules.py` and `backend/app/api/routes/analysis.py` in pure JavaScript and is verified by `frontend/tests/demoScoring.test.mjs`.

This design ensures the hosted portfolio demo has **zero server runtime cost, zero cold starts, zero file-upload attack surface**, and full interactive fidelity across every screen.

---

## 4. Database Schema (Full-Stack PostgreSQL Mode)

| Table | Purpose |
|---|---|
| `companies`, `app_users`, `organisation_invites` | Multi-tenant organizations, custom theming, role-based access, pending approvals |
| `projects`, `sample_groups` | Logical grouping of documents and sediment samples |
| `documents`, `processing_jobs`, `processing_runs` | Uploaded PDF/template metadata, async worker state, execution telemetry |
| `extracted_parameters` | Raw lab measurements as parsed from each report |
| `samples`, `sample_sources`, `sample_pair_choices` | Per-project sample identity and manual/automatic WBO+BW pairing decisions |
| `scored_parameters`, `value_provenance`, `sample_corrections` | Normalized canonical values, conversion audit trail, persistent user overrides |
| `user_norm_overrides` | Per-account what-if threshold overrides (non-destructive) |
| `ai_checks`, `ai_layout_fingerprints` | Advisory Gemini cross-check reports and daily budget tracking |
| `user_activity_log` | Engagement analytics and audit timeline |
