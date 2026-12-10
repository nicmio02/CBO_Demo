"""Which existing organisations an admin is offered when approving a sign-up.

    .venv/bin/python -m backend.tests.test_org_matching
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.services.org_matching import normalise_company_name, similar_companies  # noqa: E402

COMPANIES = [
    {"id": "1", "name": "Acme Bagger B.V."},
    {"id": "2", "name": "Gemeente Zuidervliet"},
    {"id": "3", "name": "Waterschap Rivierenland"},
    {"id": "4", "name": "Bagger Holding"},
]


def main() -> int:
    failures = 0

    def check(label: str, ok: bool) -> None:
        nonlocal failures
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    def ids(name: str, exclude: str | None = None) -> list[str]:
        return [c["id"] for c in similar_companies(name, COMPANIES, exclude)]

    check("legal form, case and punctuation are ignored",
          normalise_company_name("ACME Bagger B.V.") == "acme bagger")
    check("the same name with another legal form matches", "1" in ids("acme bagger bv"))
    # Offering one candidate too many costs the admin a glance; missing one leaves a duplicate.
    check("a one-word organisation whose name is part of the sign-up's is offered too",
          ids("acme bagger bv") == ["1", "4"])
    check("a typo matches", ids("Gemeente Zuidervleit") == ["2"])
    check("a short form contained in the full name matches", ids("Rivierenland") == ["3"])
    check("an unrelated name matches nothing", ids("Tetra Tech") == [])
    check("a shared generic word alone does not match", ids("Gemeente Noordhaven") == [])
    check("the sign-up's own new organisation is left out", "1" not in ids("Acme Bagger", exclude="1"))
    check("an empty name matches nothing", ids("B.V.") == [])
    check("a different name sharing a trade word does not match",
          similar_companies("Alice Bagger", [{"id": "1", "name": "Acme Bagger"}]) == [])
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
