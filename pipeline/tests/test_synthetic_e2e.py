"""End-to-end deterministic pipeline tests using synthetic lab reports in sample_data/pdfs/."""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.cbc_rules import evaluate_flags, run_cbc
from pipeline.matcher import match_parameters
from pipeline.orchestration import build_cbc_input, iter_sample_inputs, stored_score_values
from pipeline.sample_merger import DocumentSample, get_report_role, propose_pairings
from pipeline.smart_parser_two_pass import process_generic_report

PDF_DIR = PROJECT_ROOT / "sample_data" / "pdfs"
RULES_DB = str(PROJECT_ROOT / "data" / "CBO_rules.db")


def test_analytico_and_bw_case_b_pairing_and_scoring() -> None:
    wbo_df = process_generic_report(str(PDF_DIR / "WBO_NorthHarbor_Analytico.pdf"))
    bw2_df = process_generic_report(str(PDF_DIR / "BW_NorthHarbor_BW02_Agro.pdf"))
    bw4_df = process_generic_report(str(PDF_DIR / "BW_NorthHarbor_BW04_Agro.pdf"))

    assert sorted(wbo_df["sample_id"].unique().tolist()) == [
        "BW-01-S1", "BW-02-S1", "BW-03-S1", "BW-04-S1",
    ]
    assert bw2_df["sample_id"].unique().tolist() == ["BW-02-S1"]
    assert bw4_df["sample_id"].unique().tolist() == ["BW-04-S1"]

    doc_samples = []
    for doc_id, df in [
        ("wbo_nh", wbo_df),
        ("bw02_nh", bw2_df),
        ("bw04_nh", bw4_df),
    ]:
        fmt = str(df["source_format"].iloc[0])
        for sid, grp in df.groupby("sample_id"):
            doc_samples.append(DocumentSample(
                document_id=doc_id,
                sample_id=str(sid),
                source_format=fmt,
                role=get_report_role(fmt),
                rows=grp.to_dict(orient="records"),
            ))

    proposal = propose_pairings(doc_samples)
    assert len(proposal.pairings) == 2
    assert len(proposal.wbo_only) == 2
    assert len(proposal.orphan_supplements) == 0
    assert len(proposal.conflicts) == 0

    for pairing in proposal.pairings:
        scoring_df = match_parameters(pairing.merged_rows)
        score_map = stored_score_values(scoring_df)
        cbc_in = build_cbc_input(score_map, pairing.wbo.sample_id)
        scores, _, _, _, _, coverage = run_cbc(cbc_in, RULES_DB)
        flags = evaluate_flags(cbc_in, RULES_DB)
        assert len(scores) == 15
        assert "Zandafscheiding haalbaar" in flags
        assert flags["Zandafscheiding haalbaar"]["value"] is not None
        assert any(v >= 0.95 for v in scores.values())
        assert all(0.0 <= c["fraction"] <= 1.0 for c in coverage.values())


def test_aquon_bundled_multi_report_extraction() -> None:
    df = process_generic_report(str(PDF_DIR / "WBO_WestCanal_AQUON.pdf"))
    samples = sorted(df["sample_id"].unique().tolist())
    assert samples == ["26-001001", "26-001002", "26-001003"]
    for sid, param_rows in iter_sample_inputs(df):
        scoring_df = match_parameters(param_rows)
        score_map = {k: v for k, v in stored_score_values(scoring_df).items() if v is not None}
        assert "Zandgehalte (% ds)" in score_map
        assert "Lutumgehalte (% ds)" in score_map
        assert "pH-waarde" in score_map


if __name__ == "__main__":
    test_analytico_and_bw_case_b_pairing_and_scoring()
    test_aquon_bundled_multi_report_extraction()
    print("PASS  synthetic end-to-end pipeline tests")
