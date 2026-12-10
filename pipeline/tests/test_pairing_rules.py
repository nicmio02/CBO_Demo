"""Which samples propose_pairings pairs: one-to-one, conflicts, user choices.

Pure: no database, no PDFs.

    .venv/bin/python -m pipeline.tests.test_pairing_rules
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.sample_merger import (  # noqa: E402
    DocumentSample,
    PairChoice,
    pairing_display_name,
    propose_pairings,
)

WBO_ROWS = [{"parameter": "Koper", "value": "45", "unit": "mg/kg ds"}]
BW_ROWS = [{"parameter": "Klei-humus (CEC)", "value": "229", "unit": "mmol+/kg"}]


def wbo(document_id: str, name: str, source_format: str = "analytico_new", koper: str = "45") -> DocumentSample:
    return DocumentSample(document_id, name, source_format, "wbo",
                          [{"parameter": "Koper", "value": koper, "unit": "mg/kg ds"}])


def bw(document_id: str, name: str, cec: str = "229") -> DocumentSample:
    """A BW sample; give another `cec` to make a revised version."""
    return DocumentSample(document_id, name, "bemestingswijzer_standalone", "supplement",
                          [{"parameter": "Klei-humus (CEC)", "value": cec, "unit": "mmol+/kg"}])


def pairs(proposal) -> set[tuple[str, str]]:
    return {(p.wbo.sample_id, p.supplement.sample_id) for p in proposal.pairings}


def statuses(proposal) -> dict[str, str]:
    return {o.doc_sample.sample_id: o.orphan_status
            for o in [*proposal.wbo_only, *proposal.orphan_supplements, *proposal.failed_recoveries]}


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    # One WBO, one BW per point: plain pairing, unchanged behaviour.
    p = propose_pairings([wbo("w", "BW_23-S1"), bw("b", "BC BW-23-S1"), wbo("w", "BW_24-S1")])
    check(pairs(p) == {("BW_23-S1", "BC BW-23-S1")} and not p.conflicts,
          "a WBO and BW with the same key pair")
    check(statuses(p) == {"BW_24-S1": "standalone"}, "a WBO without a partner stays standalone")

    # The same BW certificate in two files: the copy is set aside, the pair
    # is made, and the merge records the other document.
    p = propose_pairings([wbo("w", "BW_23-S1"), bw("b1", "BC BW-23-S1"), bw("b2", "BC BW-23-S1")])
    check([(x.supplement.document_id, x.supplement_duplicate_document_ids) for x in p.pairings] == [("b1", ["b2"])]
          and not p.conflicts and not p.orphan_supplements,
          "an identical second copy of a BW is set aside, not a conflict")

    # A revised BW (second document, same sample, other values) matches the
    # same WBO: a conflict, so nothing is paired and both sides are flagged.
    p = propose_pairings([wbo("w", "BW_23-S1"), bw("b1", "BC BW-23-S1"), bw("b2", "BC BW-23-S1", cec="231")])
    check(not p.pairings and len(p.conflicts) == 1 and len(p.conflicts[0].candidates) == 2,
          "one WBO matching two BWs is one conflict with two candidates, not two merges")
    check(statuses(p) == {"BW_23-S1": "pairing_conflict", "BC BW-23-S1": "pairing_conflict"},
          "the samples in a conflict are flagged as such")

    # The user picks one of the two: that pair is made, the other BW is an orphan.
    pick = PairChoice("w", "BW_23-S1", "b2", "BC BW-23-S1", "pair")
    p = propose_pairings([wbo("w", "BW_23-S1"), bw("b1", "BC BW-23-S1"), bw("b2", "BC BW-23-S1", cec="231")], [pick])
    check([(x.wbo.document_id, x.supplement.document_id, x.manual) for x in p.pairings] == [("w", "b2", True)]
          and not p.conflicts, "picking a candidate resolves the conflict with that pair")
    check([(o.doc_sample.document_id, o.orphan_status) for o in p.orphan_supplements] == [("b1", "unmatched_orphan")],
          "the BW that was not picked becomes an ordinary orphan")

    # Two WBO versions and two BW versions: picking one pair lets the other
    # two pair automatically, since each is then the other's only match.
    docs = [wbo("w1", "BW_23-S1"), wbo("w2", "BW_23-S1", koper="47"),
            bw("b1", "BC BW-23-S1"), bw("b2", "BC BW-23-S1", cec="231")]
    p = propose_pairings(docs, [PairChoice("w1", "BW_23-S1", "b1", "BC BW-23-S1", "pair")])
    check({(x.wbo.document_id, x.supplement.document_id) for x in p.pairings} == {("w1", "b1"), ("w2", "b2")},
          "after one pick in a two-by-two conflict the remaining pair forms on its own")

    # Case C keys on the MV number only: the layers of one MV in one WBO
    # document all take that MV's BemestingsWijzer, as they always have.
    def omegam(document_id, name, ref, koper="45"):
        return DocumentSample(document_id, name, "omegam", "wbo",
                              [{"parameter": "Koper", "value": koper, "unit": "mg/kg ds"},
                               {"parameter": "__meta_monsterreferentie", "value": ref, "unit": ""}])

    envelope_bw = DocumentSample("e", "8745803", "bemestingswijzer", "supplement",
                                 [*BW_ROWS, {"parameter": "__meta_monsterreferentie",
                                             "value": "ALE4_OW_MV45_S (52-97)", "unit": ""}])
    layers = [omegam("w", "8258759", "ALE4_OW_MV45_S (7-51)"), omegam("w", "8258760", "ALE4_OW_MV45_V (35-76)")]
    p = propose_pairings([*layers, envelope_bw])
    check(pairs(p) == {("8258759", "8745803"), ("8258760", "8745803")} and not p.conflicts,
          "one Case C BemestingsWijzer pairs with every layer of its MV in one WBO document")
    copy = omegam("w2", "8258759", "ALE4_OW_MV45_S (7-51)")
    p = propose_pairings([*layers, copy, envelope_bw])
    check(len(p.pairings) == 2 and not p.conflicts
          and [x.wbo_duplicate_document_ids for x in p.pairings if x.wbo.sample_id == "8258759"] == [["w2"]],
          "the same WBO certificate in a second file (a compound report) is set aside")
    revised = omegam("w2", "8258759", "ALE4_OW_MV45_S (7-51)", koper="52")
    p = propose_pairings([*layers, revised, envelope_bw])
    check(not p.pairings and len(p.conflicts) == 1,
          "a BemestingsWijzer matching different WBO samples in two documents is a conflict")

    # Keeping an automatic pair separate.
    keep_apart = PairChoice("w", "BW_23-S1", "b", "BC BW-23-S1", "separate")
    p = propose_pairings([wbo("w", "BW_23-S1"), bw("b", "BC BW-23-S1")], [keep_apart])
    check(not p.pairings and statuses(p) == {"BW_23-S1": "standalone", "BC BW-23-S1": "unmatched_orphan"},
          "a pair the user kept separate is not made")

    # Pairing by hand what the keys do not match, across formats with no case.
    synlab = wbo("s", "Monster 7", source_format="synlab")
    p = propose_pairings([synlab, bw("b", "BC BW-23-S1")],
                         [PairChoice("s", "Monster 7", "b", "BC BW-23-S1", "pair")])
    check(pairs(p) == {("Monster 7", "BC BW-23-S1")} and p.pairings[0].case == "manual",
          "a hand pairing works where no case or key applies")
    check(pairing_display_name(p.pairings[0]) == "Monster 7", "a hand pairing is named after its WBO sample")

    # A choice naming a sample that is gone is ignored.
    p = propose_pairings([wbo("w", "BW_23-S1"), bw("b", "BC BW-23-S1")],
                         [PairChoice("w", "BW_99-S1", "b", "BC BW-23-S1", "pair")])
    check(pairs(p) == {("BW_23-S1", "BC BW-23-S1")}, "a choice for a sample that no longer exists has no effect")

    # A failed Case D recovery can be paired by hand, and is flagged otherwise.
    failed = DocumentSample("e", "envelope-1", "analytico_envelope", "supplement",
                            [*BW_ROWS, {"parameter": "__meta_mv_recovery_failed", "value": "1", "unit": ""}])
    analytico = wbo("w", "MV01 (S1)")
    p = propose_pairings([analytico, failed])
    check(statuses(p) == {"MV01 (S1)": "standalone", "envelope-1": "failed_mv_recovery"},
          "a failed recovery is still flagged for review")
    p = propose_pairings([analytico, failed], [PairChoice("w", "MV01 (S1)", "e", "envelope-1", "pair")])
    check(pairs(p) == {("MV01 (S1)", "envelope-1")} and not p.failed_recoveries,
          "a failed recovery paired by hand merges")

    # Case E: an AL-West WBO sample is named by its lab number and carries the
    # client's sample name as its reference; the BW is named by that name.
    def alwest(lab_nr: str, name: str) -> DocumentSample:
        return DocumentSample("a", lab_nr, "alwest", "wbo", [
            *WBO_ROWS, {"parameter": "__meta_monsterreferentie", "value": name, "unit": ""}])
    p = propose_pairings([alwest("507216", "WBMM02"), alwest("507215", "WBMM01"),
                          bw("b", "WBMM02"), bw("c", "SMM04")])
    check(pairs(p) == {("507216", "WBMM02")} and pairing_display_name(p.pairings[0]) == "WBMM02",
          "an AL-West WBO pairs with the BW of the same sample name and is shown by that name")
    check(statuses(p) == {"507215": "standalone", "SMM04": "unmatched_orphan"},
          "AL-West samples without a matching name stay unpaired")

    print()
    print("PASS" if not failures else f"FAIL  {failures} check(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
