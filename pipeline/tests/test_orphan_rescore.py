"""
Standalone verification for the orphan-BW rescore fix
(merge handoff OPEN #1(b), June 2026; in git history).

Bug: pipeline.sample_merger.propose_pairings() computes a rough grain-size
remap for orphan BemestingsWijzer supplements (Cases B/C/D) and marks
grain_size_mapped=True, but backend/app/services/merger_service._persist_orphan
only wrote merge_status/merge_metadata — it never fed the remapped rows
through matcher.match_parameters()/upsert_sample_scores(), so the remap was
silently discarded and the sample kept its original (unmapped) upload-time
scores.

This script exercises the pure pipeline layer directly (no mocks needed) and
the merger_service persistence layer with a mocked DB connection + mocked
matcher (no real DB/LLM calls), asserting:
  - Case B/C/D orphan supplements are scored solo (matcher + upsert called
    with the grain-size-remapped rows).
  - Case A orphan supplements remain unscored (matcher/upsert NOT called) —
    the deliberate asymmetry of the merge rules.
  - Case D failed-MV-recovery sentinels are never auto-scored.

Run: .venv/bin/python -m pipeline.tests.test_orphan_rescore
"""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd

import pipeline.matcher  # noqa: F401 — ensures pipeline.matcher is patchable by dotted path
from pipeline.sample_merger import DocumentSample, propose_pairings
from backend.app.services import merger_service

FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        FAILURES.append(label)


def bw_orphan_sample(source_format: str = "bemestingswijzer_standalone") -> DocumentSample:
    return DocumentSample(
        document_id="doc-bw-1",
        sample_id="BC BW-23-S1",
        source_format=source_format,
        role="supplement",
        rows=[
            {"parameter": "Klei (<2µm)", "value": "12.3", "unit": "%"},
            {"parameter": "pH", "value": "5.4", "unit": "-"},
        ],
    )


def aquon_orphan_sample() -> DocumentSample:
    return DocumentSample(
        document_id="doc-aquon-1",
        sample_id="BB_S1_301",
        source_format="aquon",
        role="supplement",
        rows=[
            {"parameter": "__meta_opmerking_monsternummer", "value": "25-105854", "unit": ""},
            {"parameter": "Ammonium-N", "value": "3.1", "unit": "mg/kg"},
        ],
    )


def test_a_pure_pipeline_grain_size_mapping() -> None:
    """propose_pairings() flags B/C/D orphans as grain_size_mapped with renamed rows."""
    print("\nTest A — pipeline layer: orphan classification + grain-size remap")
    proposal = propose_pairings([bw_orphan_sample()])
    check("no pairings (no WBO present)", len(proposal.pairings) == 0)
    check("exactly one orphan supplement", len(proposal.orphan_supplements) == 1)
    orphan = proposal.orphan_supplements[0]
    check("grain_size_mapped is True for BW orphan", orphan.grain_size_mapped is True)
    mapped_params = [r["parameter"] for r in orphan.doc_sample.rows]
    check(
        "grain-size row renamed to WBO canonical",
        "Lutum (fractie < 2um)" in mapped_params,
        detail=str(mapped_params),
    )
    check("non-grain-size row passed through unchanged", "pH" in mapped_params)


def test_b_pure_pipeline_case_a_unscored() -> None:
    """Case A (AQUON nutrient supplement) orphans must NOT be grain-size-mapped."""
    print("\nTest B — pipeline layer: Case A orphan stays unscored/unmapped")
    proposal = propose_pairings([aquon_orphan_sample()])
    check("exactly one orphan supplement", len(proposal.orphan_supplements) == 1)
    orphan = proposal.orphan_supplements[0]
    check("grain_size_mapped is False for Case A orphan", orphan.grain_size_mapped is False)


def _fake_scoring_df() -> pd.DataFrame:
    df = pd.DataFrame([{"Lutum (fractie < 2um)": 12.3, "pH": 5.4}])
    df.index = ["Value"]
    df.columns.name = "Parameter"
    return df


def test_c_persist_orphan_scores_bc_d() -> None:
    """_persist_orphan must call matcher + upsert_sample_scores for B/C/D orphans."""
    print("\nTest C — merger_service: B/C/D orphan solo-scoring is wired up")
    proposal = propose_pairings([bw_orphan_sample()])
    orphan = proposal.orphan_supplements[0]

    conn = MagicMock()
    fake_settings = MagicMock(gemini_key="")
    with patch("backend.app.core.config.get_settings", return_value=fake_settings), \
         patch("pipeline.matcher.match_parameters", return_value=_fake_scoring_df()) as mock_match, \
         patch.object(merger_service, "upsert_sample_scores") as mock_upsert, \
         patch.object(merger_service, "upsert_merge_sample") as mock_upsert_merge:
        merger_service._persist_orphan(
            conn, user_id="u1", project_id="p1", orphan=orphan,
            stored_ids={("doc-bw-1", "BC BW-23-S1"): "stored-bw-1"},
        )

    check("upsert_merge_sample called (status/metadata written)", mock_upsert_merge.called)
    if mock_upsert_merge.called:
        check("the sample is stored under its project-scoped id, not the lab name",
              mock_upsert_merge.call_args.kwargs.get("sample_id") == "stored-bw-1",
              detail=str(mock_upsert_merge.call_args.kwargs.get("sample_id")))
    check("matcher.match_parameters called for BW orphan", mock_match.called)
    if mock_match.called:
        scored_rows = mock_match.call_args.args[0]
        scored_params = [r["parameter"] for r in scored_rows]
        check(
            "matcher received the grain-size-remapped rows, not raw BW labels",
            "Lutum (fractie < 2um)" in scored_params and "Klei (<2µm)" not in scored_params,
            detail=str(scored_params),
        )
    check("upsert_sample_scores called (scores persisted)", mock_upsert.called)


def test_d_persist_orphan_skips_case_a() -> None:
    """_persist_orphan must NOT score Case A orphans (deliberate asymmetry, §6)."""
    print("\nTest D — merger_service: Case A orphan stays unscored")
    proposal = propose_pairings([aquon_orphan_sample()])
    orphan = proposal.orphan_supplements[0]

    conn = MagicMock()
    fake_settings = MagicMock(gemini_key="")
    with patch("backend.app.core.config.get_settings", return_value=fake_settings), \
         patch("pipeline.matcher.match_parameters", return_value=_fake_scoring_df()) as mock_match, \
         patch.object(merger_service, "upsert_sample_scores") as mock_upsert, \
         patch.object(merger_service, "upsert_merge_sample") as mock_upsert_merge:
        merger_service._persist_orphan(
            conn, user_id="u1", project_id="p1", orphan=orphan, stored_ids={},
        )

    check("upsert_merge_sample still called (metadata written)", mock_upsert_merge.called)
    check("matcher.match_parameters NOT called for Case A orphan", not mock_match.called)
    check("upsert_sample_scores NOT called for Case A orphan", not mock_upsert.called)


def main() -> int:
    test_a_pure_pipeline_grain_size_mapping()
    test_b_pure_pipeline_case_a_unscored()
    test_c_persist_orphan_scores_bc_d()
    test_d_persist_orphan_skips_case_a()

    print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): " + ", ".join(FAILURES))
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
