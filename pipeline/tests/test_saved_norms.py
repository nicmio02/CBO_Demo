"""A user's changed norms are saved per account and used by every analysis of
that account until reset .

Saves, reads back, analyses, resets; another account is unaffected; a refused
change keeps the saved ones; a saved change whose criterion was removed is
reported and not used; a default that changed after saving is flagged.

Calls the routes in backend/app/api/routes/norms.py and analysis.py, with a
sample entered through the manual-entry route. Needs a throwaway Postgres,
never a real database: it truncates every table it touches.

    CBC_DATABASE_URL='postgresql://postgres:test@127.0.0.1:55432/cbctest?sslmode=disable' \\
        .venv/bin/python -m pipeline.tests.test_saved_norms
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_UPLOADS = tempfile.TemporaryDirectory()
os.environ["CBC_UPLOAD_DIR"] = _UPLOADS.name

from fastapi import HTTPException  # noqa: E402

from backend.app.api.deps import AuthContext  # noqa: E402
from backend.app.api.routes import analysis, documents, norms  # noqa: E402
from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database import get_conn, init_database  # noqa: E402
from backend.app.models import (  # noqa: E402
    AnalysisDistanceRequest,
    AnalysisRequest,
    ManualEntryIn,
    ManualSampleIn,
    NormOverrideIn,
    SavedNormsIn,
)
from pipeline.tests.test_manual_entry_api import _run_inline, _sample_id  # noqa: E402
from pipeline.tests.test_reprocess_preserves_edits import USER, _guard, _reset  # noqa: E402

ME = AuthContext(user_id=USER)
OTHER = "other-user"
SILT = "Silt (2um < fractie < 63um)"
SILT_30 = NormOverrideIn(target="Betonzand", parameter=SILT, max=30)


def _betonzand(sample_id: str, user_id: str = USER):
    with contextlib.redirect_stdout(io.StringIO()):
        result = analysis.run_analysis(AnalysisRequest(sample_ids=[sample_id]), user_id=user_id)
    sample = result.samples[0]
    silt = next(c for c in sample.criteria["Betonzand"] if c.parameter == SILT)
    return sample.scores["Betonzand"], silt


def _silt_distance_status(sample_id: str) -> str | None:
    with contextlib.redirect_stdout(io.StringIO()):
        distance = analysis.analysis_closest(
            AnalysisDistanceRequest(sample_ids=[sample_id], target="Betonzand"), user_id=USER,
        )
    return next((feature.status for feature in distance.features if feature.feature == SILT), None)


PROJECT = "proj-norms"


def main() -> int:
    settings = get_settings()
    _guard(settings)
    init_database(settings=settings)
    documents.enqueue = _run_inline

    failures = 0

    def check(ok: bool, label: str) -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1

    with get_conn(settings) as conn:
        _reset(conn)
        conn.execute("TRUNCATE user_norm_overrides")
        conn.commit()
        conn.execute(
            "INSERT INTO projects (id, name, company_id, owner_user_id, created_by, created_at, updated_at) "
            "VALUES (%s, %s, NULL, %s, %s, now(), now()) ON CONFLICT DO NOTHING",
            (PROJECT, PROJECT, USER, USER),
        )
        conn.commit()

    # Silt 25 % md fails Betonzand's <= 3; sand 65 passes its >= 60.
    entry = ManualEntryIn(title="Normen", project_id=PROJECT, samples=[ManualSampleIn(name="N1", values={"lutum": 10, "silt": 25, "zand": 65})])
    document = documents.create_manual_entry(entry, current_user=ME)
    with get_conn(settings) as conn:
        sample_id = _sample_id(conn, document.id, "N1")

    score, silt = _betonzand(sample_id)
    check(norms.list_saved_norms(user_id=USER) == [] and score == 0.5 and not silt.norm_overridden,
          f"without saved norms the default applies (Betonzand {score})")
    status_before = _silt_distance_status(sample_id)

    saved = norms.save_norms(SavedNormsIn(overrides=[SILT_30]), current_user=ME)
    check(len(saved) == 1 and saved[0].max == 30 and saved[0].default_max == 3 and saved[0].saved_default_max == 3
          and not saved[0].default_changed and not saved[0].stale,
          "a change is saved with the default it replaces")
    score, silt = _betonzand(sample_id)
    check(score == 1.0 and silt.norm_overridden and silt.max == 30 and silt.default_max == 3,
          f"every analysis then uses it (Betonzand {score}, silt norm {silt.max}, default {silt.default_max})")
    status_after = _silt_distance_status(sample_id)
    check(status_before == "Failing" and status_after == "Passing",
          f"the distance-to-norm view uses it too (silt {status_before} -> {status_after})")
    check(norms.list_saved_norms(user_id=OTHER) == [], "another account has no saved norms")

    try:
        norms.save_norms(SavedNormsIn(overrides=[NormOverrideIn(target="Betonzand", parameter=SILT, min=5, max=2)]),
                         current_user=ME)
        refused = False
    except HTTPException as exc:
        refused = exc.status_code == 422
    check(refused and len(norms.list_saved_norms(user_id=USER)) == 1,
          "an unusable change is refused and the saved ones stay")

    with get_conn(settings) as conn:
        conn.execute("UPDATE user_norm_overrides SET default_max = 5 WHERE user_id = %s", (USER,))
        conn.execute(
            "INSERT INTO user_norm_overrides (user_id, target, parameter, min_value, max_value, default_min, "
            "default_max, updated_by, updated_at) VALUES (%s, 'Betonzand', 'Bestaat niet', NULL, 1, NULL, 2, %s, now())",
            (USER, USER),
        )
        conn.commit()
    listed = {item.parameter: item for item in norms.list_saved_norms(user_id=USER)}
    check(listed[SILT].default_changed and listed[SILT].saved_default_max == 5 and listed[SILT].default_max == 3,
          "a default that changed since saving is flagged")
    check(listed["Bestaat niet"].stale, "a saved change for a removed criterion is reported as stale")
    score, _ = _betonzand(sample_id)
    check(score == 1.0, "and is left out of the analysis without breaking it")

    norms.save_norms(SavedNormsIn(overrides=[]), current_user=ME)
    score, silt = _betonzand(sample_id)
    check(norms.list_saved_norms(user_id=USER) == [] and score == 0.5 and not silt.norm_overridden,
          "resetting returns every analysis to the default norms")

    with get_conn(settings) as conn:
        _reset(conn)
        conn.execute("TRUNCATE user_norm_overrides")
        conn.commit()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
