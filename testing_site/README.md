# CBC Pipeline Evaluation Workbench

A local website for seeing and checking what the CBO backend does to a lab
report. It shows every step: page selection, extraction, parameter matching,
unit and DS/MD conversion, derived values, merging a WBO with its
BemestingsWijzer, and CBC scoring. It can grade the results against values a
person has checked.

It runs the main site's own code. Everything it calls is imported from
`pipeline/`, the same functions the backend calls, so a change to the main
site's logic shows up here on the next run. It never touches the main site's
database.

## Run it

```
testing_site/run.sh           # http://127.0.0.1:8200
testing_site/run.sh --dev     # UI with hot reload on http://127.0.0.1:5174
```

Change the port with `TESTING_SITE_PORT=8300 testing_site/run.sh`. You need the
project's `.venv` (see `pipeline/tests/baseline.py`) and Node. The site only
listens on 127.0.0.1 and has no login.

Extraction and matching never use AI, so every run is deterministic. Gemini
only powers the optional AI cross-check (advice, as on the live site's Admin →
AI checks tab). The site reads `GEMINI_KEY` from `backend/.env`,
`testing_site/.env` or the environment, and each run has a switch for it; with
it on, Gemini reads each PDF once and the Extraction tab's **AI check** section
compares its reading with the parser's. A PDF in an unknown format yields no
rows either way, as on the live site.

## Using it

1. Create a session and drop in one or more PDFs. Put a WBO and its
   BemestingsWijzer in the same session if you want the merge step to have
   something to pair.
2. Press **Run pipeline**. Each tab is one stage:
   - **Extraction**: page classification, detected format, certificates, what
     each parser returned, rows removed as junk or duplicates, the final
     stored table.
   - **Matching**: every decision the matcher made for each lab label (alias,
     unmatched, below threshold, derived, skipped), with the matcher's own log of
     each conversion.
   - **Merge**: roles, match keys, pairings, overlaps, and supplement rows that
     were filled in or dropped.
   - **Scoring**: the score and coverage per target, and the criteria behind
     each. Click a parameter to trace its value back to the PDF page.
3. **Ground truth**: check a PDF's extracted values once (✓, ✎ correct it,
   ✗ shouldn't exist), add anything it missed, and optionally say which
   canonical each label should match. Answers are keyed by the file's SHA-256,
   so every later run of the same file, in any session, is graded against them.
4. **Accuracy** reports:
   - precision and recall against the ground truth;
   - a truth-fed rerun of matching and scoring, which shows what the
     extraction errors cost in scores;
   - a diff against the previous run of the same PDF, labelled with the git
     commit of each run so you can tell which code change caused it.

5. **Reports**: once a run completes, the session window offers two Markdown
   downloads. The *Summary report* has the findings, what each stage
   decided, the scores, and accuracy. The *Full report* adds every page,
   extracted row, matcher decision and log, merged row and scoring criterion.
   Both are also served at
   `/api/sessions/<session>/runs/<run>/report.md?detail=summary|full`.

"Found on page N" links come from searching the parser's page text for the
label, because the parsers don't record page numbers.

## How it stays in step with the main site

Every step that decides a value between extraction and a score lives in
`pipeline/`, and both the backend and this site call it:

| Step | Shared code |
|---|---|
| Default page selection | `pipeline/page_selection.py` |
| Extraction | `pipeline/smart_parser_two_pass.py`; the optional `trace` argument collects evidence and never changes the result |
| Confidence threshold, per-sample loop | `pipeline/orchestration.py` |
| Database round trip (text values, -1 → NULL, latest write wins) | `pipeline/orchestration.py` |
| Merge grouping, rebuild, ids | `pipeline/sample_merger.py` |
| Scoring input | `pipeline/orchestration.py` · `build_cbc_input` |

If you add logic to the backend that changes a value, put it in `pipeline/`
and call it from both places. Two tests check that this holds:

```
.venv/bin/python -m testing_site.tests.test_linkage   # source check: no copied logic, no backend imports
.venv/bin/python -m testing_site.tests.test_parity    # runs sample_data projects through backend code and this site; results must match
```

## What it does not reproduce

- Behaviour that only exists in database queries: the analysis data view's
  `DISTINCT ON`, and a merge proposal overwriting a renamed sample's display
  name.
- Timing. Here all PDFs are processed in upload order and then merged. On the
  live site the merge only happens when someone presses "pair reports".
- Other samples in the same live account.
- The AI check's fingerprint memory: here every document counts as new.

## Data

Runtime uploads and sessions (`testing_site/data/`) are gitignored.
A synthetic ground-truth benchmark for `sample_data/pdfs/WBO_NorthHarbor_Analytico.pdf`
is included in `testing_site/ground_truth/` so accuracy grading works out of the box.
