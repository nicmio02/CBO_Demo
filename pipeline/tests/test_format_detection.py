"""Which parser a report's text is routed to (smart_parser_two_pass.detect_format).

Run: .venv/bin/python -m pipeline.tests.test_format_detection
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.smart_parser_two_pass import detect_format  # noqa: E402

SYNLAB_HEADER = "Analyse                Eenheid Q            001             002\n"


def main() -> int:
    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    sgs = ("Analyserapport\nHet onderzoek is uitgevoerd door SGS Environmental Analytics, "
           "gevestigd aan de Steenhouwerstraat 15\n" + SYNLAB_HEADER)
    check(detect_format(sgs) == "synlab", "an SGS certificate goes to the SYNLAB parser")
    mention = ("Analysecertificaat Eurofins\nDe grondwatermonsters zijn geanalyseerd door "
               "SGS Environmental Analytics.\n")
    check(detect_format(mention) != "synlab", "a mention of SGS without its table is not SYNLAB")

    agro = ("Rapport\nBemestingsonderzoek    Eurofins Agro\nperceel 5 beperkt\n"
            "N-totale bodemvoorraad kg N/ha  3090\n")
    check(detect_format(agro) == "bemestingswijzer",
          "an Agro Bemestingsonderzoek goes to the BemestingsWijzer parsers")
    agro_p = ("Bemestingsonderzoek    Eurofins Agro\ngras P-wetgeving\n"
              "Methode        Resultaat     Eenheid     Methode     RvA\n"
              "P-plantbeschikbaar   3,2   mg P/kg   Em: CCL3\n")
    check(detect_format(agro_p) == "bemestingswijzer",
          "the phosphate-only Agro report goes to the BemestingsWijzer parsers")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
