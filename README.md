# CBC Bagger Classification Platform

[![CI](https://img.shields.io/badge/CI-GitHub%20Actions-236b38?logo=githubactions&logoColor=white)](.github/workflows/ci.yml)
[![Live Demo](https://img.shields.io/badge/Live%20Demo-Interactive%20Static%20Site-ffb13d?style=flat)](https://nicmio02.github.io/CBO_Demo/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](backend/requirements.txt)
[![React 19](https://img.shields.io/badge/React-19%20%2B%20Vite-61DAFB?logo=react&logoColor=black)](frontend/package.json)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A full-stack environmental engineering web application and deterministic document-parsing pipeline built for the **Circulaire Bagger Consortium (CBC)**. It ingests heterogeneous Dutch soil and sediment laboratory reports (PDF or Excel/manual entry), normalizes physical and chemical parameters across measurement bases and units, pairs complementary reports automatically, and evaluates dredged sediment (*bagger*) suitability across **15 circular reuse targets** with full parameter-level provenance.

> **Portfolio Edition Note:** This public repository contains zero real client data. All bundled laboratory reports (`sample_data/pdfs/`), demo organizations, user accounts, and evaluation benchmarks are 100% synthetic.

---

## Try the Live Interactive Demo

The repository automatically deploys a **zero-backend static interactive demo** (`VITE_DEMO_MODE=1`) to GitHub Pages.

- **Instant exploration**: Opens directly into a pre-loaded synthetic harbor dredging project with 4 sediment samples (including paired WBO + agronomic supplement samples).
- **Live client-side scoring engine**: Every interaction—editing **What-If Norms**, applying **Value Corrections**, adding **Manual Samples**, or toggling **Report Pairings**—recalculates all 15 CBC target scores, coverage fractions, and Distance-to-Pass charts live in the browser via a pure-JS port of `pipeline/cbc_rules.py`.
- **Simulated PDF upload**: Arbitrary file uploads are disabled in the public static demo for security; visitors can queue bundled synthetic lab reports (**Eurofins Analytico**, **Eurofins Agro BemestingsWijzer**, **AQUON**) to watch the upload → job queue → extraction workflow run.
- **One-click Role Switcher**: Toggle between **User View** and **Admin View** in the top banner to inspect multi-tenant branding, upload monitoring alerts, engagement analytics, pending account approvals, and advisory **Gemini AI Cross-Checks**.

---

## Screenshots

| Analysis Dashboard & Suitability Scores | Interactive What-If Norm Editor |
| :---: | :---: |
| ![Analysis Dashboard](docs/screenshots/01-analysis-dashboard.png) | ![Norm Editor](docs/screenshots/03-norm-editor.png) |

| Simulated Lab Upload (Static Demo) | Multi-Tenant Admin & Engagement |
| :---: | :---: |
| ![Simulated Upload](docs/screenshots/04-simulated-upload.png) | ![Admin Engagement](docs/screenshots/08-admin-engagement.png) |

| Advisory Gemini AI Cross-Checks | Document Archive & PDF Viewer |
| :---: | :---: |
| ![Admin AI Checks](docs/screenshots/07-admin-ai-checks.png) | ![Files Archive](docs/screenshots/05-files-archive.png) |

---

## Engineering Highlights

### 1. Why Deterministic Multi-Lab Parsing + Isolated Advisory AI?
Regulatory and environmental reuse decisions must be **100% reproducible and auditable**. Sending laboratory PDFs directly to an LLM for extraction risks silent hallucinations and non-reproducible numbers. Instead, this system enforces a strict separation:

- **Deterministic Extraction (`pipeline/parsers/`)**: Dedicated parsers for **8 Dutch lab report layouts** (Eurofins Analytico old/new/envelope, Eurofins Omegam, Eurofins Agro BemestingsWijzer, AQUON multi-report bundles, SYNLAB / SGS, and positional AL-West reports).
- **OCR / Scan Guard (`pipeline/scan_check.py`)**: Detects scanned/OCR'd PDFs and refuses silent numeric reads, flagging them cleanly instead of ingesting OCR typos.
- **Basis & Unit Normalization (`pipeline/matcher.py`, `pipeline/matcher_config.py`)**: Resolves lab aliases to 41+ canonical parameters, converts units deterministically (e.g., `mg P2O5/100 g → mg P2O5/kg`, `mmol+/kg → mg K2O/kg` via molar mass), and converts grain-size cumulative distributions between **mineral-parts (`% MD`)** and **dry-solids (`% DS`)** bases using $L = 1 - \text{organic} - \text{CaCO}_3 - \text{gravel}$.
- **Multi-Report Sample Pairing (`pipeline/sample_merger.py`)**: Automatically matches environmental sediment reports (WBO) with separate agronomic nutrient reports (*BemestingsWijzer*) across 5 real-world lab pairing patterns, resolving overlaps, preserving WBO authority, and flagging ambiguous conflicts for user review.
- **Gemini Strictly as a Cross-Checker (`pipeline/ai_crosscheck.py`, `backend/app/services/ai_checks.py`)**: Google Gemini independently reads flagged or spot-checked PDFs on a background thread and compares its reading against the deterministic parser to surface missed rows or alias suggestions for admins—**AI output never enters `extracted_parameters` or `scored_parameters`**.

### 2. Full Value Provenance & Live What-If Scoring
- **On-Demand Rule Evaluation (`pipeline/cbc_rules.py`)**: Rules live in version-controlled CSVs (`data/rules/*.csv`) compiled into `data/CBO_rules.db` via `scripts/build_rules_db.py`. Scores are computed live on request—updating a rule or saving a user what-if norm override takes effect immediately without reprocessing PDFs.
- **Transparency & Coverage**: Missing parameters are never counted as failures; every score carries a weighted **coverage fraction** (`criteria_present / criteria_total`), per-criterion pass/fail status, plausibility warnings, and provenance tracing back to the source lab row and conversion formula.

### 3. Built-in Accuracy & Parity Workbench (`testing_site/`)
A standalone local evaluation application (`testing_site/`) lets engineers drop in lab PDFs, inspect every intermediate pipeline stage (page classification → extraction → matching log → merge resolution → scoring), grade outputs against SHA-256-keyed ground truth, and measure extraction precision/recall and downstream score impact across commits. Automated linkage and parity tests (`testing_site/tests/test_linkage.py`, `test_parity.py`) verify the workbench executes the exact same `pipeline/` code as production.

---

## Architecture

```mermaid
flowchart LR
    user["Browser (React 19 + Vite)"] --> fe["Frontend SPA"]
    fe -->|"VITE_DEMO_MODE=1"| demo["In-Browser Demo API + JS Scoring Engine"]
    fe -->|"Full-Stack Mode (/api/*)"| api["FastAPI Backend"]

    api --> pg["PostgreSQL (documents, samples, jobs, norms)"]
    api --> queue["Worker Pool (job_queue.py)"]
    queue --> parser["Deterministic Lab Parsers (8 formats)"]
    parser --> matcher["Canonical Matcher + DS/MD Converter"]
    matcher --> merger["WBO + BW Sample Merger"]
    merger --> pg

    api --> rules["CBC Rule Engine (cbc_rules.py + CBO_rules.db)"]
    queue -.->|"Advisory only (never writes values)"| ai["Gemini AI Cross-Check"]
```

For a detailed technical breakdown of modules, database schema, transparency contracts, and design decisions, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Quickstart

### Option 1: Run the Static Browser-Only Demo (No Docker or DB Needed)
```bash
cd frontend
npm install
npm run dev:demo
```
Open `http://127.0.0.1:5173`.

### Option 2: Run the Full Stack with Docker Compose (PostgreSQL + FastAPI + React)
```bash
docker compose up --build
```
On first boot, the backend automatically initializes PostgreSQL and runs `scripts/seed_demo_db.py` to parse the synthetic PDFs in `sample_data/pdfs/` through the real pipeline and create local demo accounts:
- **URL:** `http://localhost:8080`
- **User login:** `demo@example.com` / `demo1234`
- **Admin login:** `admin@example.com` / `admin1234`

### Option 3: Launch the Pipeline Evaluation Workbench (`testing_site/`)
```bash
testing_site/run.sh
```
Open `http://127.0.0.1:8200` and drop `sample_data/pdfs/WBO_NorthHarbor_Analytico.pdf` into a session—a matching synthetic ground-truth file is already included in `testing_site/ground_truth/` so precision/recall grading works immediately.

---

## Running Tests

```bash
# 1. Validate rules CSVs match compiled SQLite database
python scripts/build_rules_db.py --check

# 2. Pipeline & synthetic end-to-end tests
python -m pipeline.tests.test_rules_db
python -m pipeline.tests.test_synthetic_e2e
python -m pipeline.tests.test_run_cbc_edges
python -m pipeline.tests.test_norm_overrides
python -m pipeline.tests.test_ds_md_conversion
python -m pipeline.tests.test_format_detection
python -m pipeline.tests.test_merge_rules
python -m pipeline.tests.test_pairing_rules
python -m pipeline.tests.test_plausibility
python -m pipeline.tests.test_scan_check
python -m pipeline.tests.test_manual_input

# 3. Evaluation workbench linkage & backend-parity tests
python -m testing_site.tests.test_linkage
python -m testing_site.tests.test_parity

# 4. Backend unit tests (no live Postgres required)
CBC_DATABASE_URL=postgresql://test@localhost/unused python -m backend.tests.test_auth_tokens
CBC_DATABASE_URL=postgresql://test@localhost/unused python -m backend.tests.test_grain_size
CBC_DATABASE_URL=postgresql://test@localhost/unused python -m backend.tests.test_org_matching

# 5. Frontend unit tests & JS↔Python scoring parity
cd frontend && npm test
```

---

## Repository Layout

```text
├── backend/                   # FastAPI REST API, auth, Postgres layer, async job queue
├── pipeline/                  # Pure Python extraction, matching, pairing & CBC scoring engine
│   └── parsers/               # 8 deterministic Dutch lab report parsers
├── frontend/                  # React 19 + Vite SPA (Chart.js visualizations, report builder)
│   └── src/demo/              # Pure-JS scoring engine & synthetic fixtures for static demo
├── data/
│   ├── rules/                 # Source-of-truth CBC threshold CSVs + generated Excel reference
│   └── CBO_rules.db           # Compiled SQLite rules DB (verified in CI)
├── sample_data/pdfs/          # Deterministically generated synthetic Dutch lab PDFs
├── testing_site/              # Local pipeline inspection & ground-truth accuracy workbench
├── scripts/                   # Rules DB builder, synthetic PDF generator, local DB seeder
├── deploy/                    # Reference production Docker Compose + Nginx TLS config
└── .github/workflows/         # CI test suite + automated GitHub Pages static demo deploy
```

---

## License

Released under the [MIT License](LICENSE).
