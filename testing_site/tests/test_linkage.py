"""The testing site and the backend must keep running the same code.

Reads the source, doesn't run it. Fails when:
  * testing_site/server imports anything from backend (it would then need a
    database, and would be tempted to copy what it can't import);
  * a backend call site stops using a shared helper from pipeline/, or
    redefines one locally, so its logic could drift from the testing site's;
  * the runner stops calling a pipeline entry point the backend calls.

    .venv/bin/python -m testing_site.tests.test_linkage
"""
from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SERVER = PROJECT_ROOT / "testing_site" / "server"
RUNNER = SERVER / "runner.py"

# backend file -> {pipeline module: names it must import from there and use}
SHARED = {
    "backend/app/services/pipeline.py": {
        "pipeline.orchestration": {"iter_sample_inputs", "match_min_confidence"},
        "pipeline.smart_parser_two_pass": {"process_generic_report"},
    },
    "backend/app/services/ai_checks.py": {
        "pipeline.ai_crosscheck": {"crosscheck_reasons", "layout_fingerprint", "run_crosscheck",
                                   "unknown_names"},
    },
    "backend/app/services/merger_service.py": {
        "pipeline.orchestration": {"match_min_confidence", "reloaded_param_rows"},
        "pipeline.sample_merger": {"group_into_document_samples", "merged_sample_id",
                                   "pairing_display_name", "propose_pairings", "rebuild_merged_rows",
                                   "rows_for_role"},
    },
    "backend/app/database.py": {
        "pipeline.orchestration": {"combine_stored_scores", "samples_covered_by_merges",
                                   "stored_extraction_rows", "stored_score_values"},
    },
    "backend/app/api/routes/analysis.py": {
        "pipeline.orchestration": {"build_cbc_input"},
        "pipeline.cbc_rules": {"evaluate_flags", "run_cbc"},
        "pipeline.plausibility": {"check_plausibility"},
    },
    "backend/app/services/pages.py": {
        "pipeline.page_selection": {"default_selected_pages", "extract_page_metadata"},
    },
    "backend/app/api/routes/documents.py": {
        "backend.app.services.pages": {"default_selected_pages", "extract_page_metadata"},
    },
}
# Modules that only re-export shared helpers for other backend callers.
REEXPORTS = {"backend/app/services/pages.py"}

# Entry points the backend calls that the runner must call too.
RUNNER_CALLS = {
    "process_generic_report", "default_selected_pages", "extract_page_metadata",
    "iter_sample_inputs", "match_min_confidence", "stored_extraction_rows",
    "stored_score_values", "combine_stored_scores", "reloaded_param_rows",
    "group_into_document_samples", "propose_pairings", "rebuild_merged_rows", "merged_sample_id",
    "pairing_display_name", "build_cbc_input", "run_cbc", "evaluate_flags", "rows_for_role",
    "samples_covered_by_merges", "crosscheck_reasons", "layout_fingerprint", "run_crosscheck",
    "unknown_names", "check_plausibility",
}


def parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def imports_from(tree: ast.Module) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.setdefault(node.module, set()).update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                found.setdefault(alias.name, set())
    return found


def defined_functions(tree: ast.Module) -> set[str]:
    return {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def check_server_independent() -> int:
    failures = 0
    for path in sorted(SERVER.glob("*.py")):
        bad = [m for m in imports_from(parse(path)) if m == "backend" or m.startswith("backend.")]
        ok = not bad
        failures += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {path.relative_to(PROJECT_ROOT)} imports no backend module"
              + ("" if ok else f" (imports {', '.join(bad)})"))
    return failures


def check_backend_shares() -> int:
    failures = 0
    for rel, modules in SHARED.items():
        tree = parse(PROJECT_ROOT / rel)
        imported = imports_from(tree)
        local = defined_functions(tree)
        for module, names in modules.items():
            missing = names - imported.get(module, set())
            unused = set() if rel in REEXPORTS else {n for n in names - missing if _only_imported(tree, n)}
            redefined = names & local
            ok = not (missing or unused or redefined)
            failures += not ok
            detail = []
            if missing:
                detail.append(f"not imported from {module}: {sorted(missing)}")
            if unused:
                detail.append(f"imported but never used: {sorted(unused)}")
            if redefined:
                detail.append(f"redefined locally: {sorted(redefined)}")
            print(f"  {'PASS' if ok else 'FAIL'}  {rel} uses {module}"
                  + ("" if ok else " — " + "; ".join(detail)))
    return failures


def _only_imported(tree: ast.Module, name: str) -> bool:
    """True when `name` is imported but never referenced."""
    return not any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(tree))


def check_runner_calls() -> int:
    tree = parse(RUNNER)
    called = {
        (n.func.id if isinstance(n.func, ast.Name) else n.func.attr)
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, (ast.Name, ast.Attribute))
    }
    missing = RUNNER_CALLS - called
    ok = not missing
    print(f"  {'PASS' if ok else 'FAIL'}  runner calls every shared entry point"
          + ("" if ok else f" (never calls {sorted(missing)})"))
    matcher_ok = "match_parameters" in called
    print(f"  {'PASS' if matcher_ok else 'FAIL'}  runner calls matcher.match_parameters")
    return (not ok) + (not matcher_ok)


def main() -> int:
    total = 0
    print("Testing site is independent of the backend:")
    total += check_server_independent()
    print("\nBackend uses the shared pipeline helpers:")
    total += check_backend_shares()
    print("\nRunner calls the same entry points:")
    total += check_runner_calls()
    print("\n" + ("PASS  the testing site and backend share their logic" if not total else f"{total} FAILURE(S)"))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
