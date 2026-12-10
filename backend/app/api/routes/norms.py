"""A user's own norms: changes to criteria limits, saved per account.

They apply to every analysis of that account until reset (POST /api/analysis
reads them). The rules database is never changed.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from backend.app.api.deps import AuthContext, activity_actor_metadata, get_current_user, get_user_id
from backend.app.core.config import get_settings
from backend.app.database import get_conn, list_norm_overrides, log_user_activity, replace_norm_overrides
from backend.app.models import SavedNormOut, SavedNormsIn
from backend.app.services.norm_template import DOWNLOAD_NAME, read_norm_template, write_norm_template
from backend.app.services.norms import (
    describe_saved_norms,
    load_criteria_rules,
    rows_to_save,
    validate_norm_overrides,
)
from pipeline.manual_input import TemplateError

router = APIRouter(prefix="/api/norms", tags=["norms"])

# The filled-in template is about 15 KB; this leaves ample room for formatting.
MAX_NORM_TEMPLATE_BYTES = 2 * 1024 * 1024
# A file with a mistake in every row would otherwise give a message of 116 lines.
MAX_PROBLEMS_SHOWN = 10
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _saved(conn, user_id: str, rules: list[dict]) -> list[SavedNormOut]:
    return [SavedNormOut(**item) for item in describe_saved_norms(list_norm_overrides(conn, user_id), rules)]


def _rules() -> list[dict]:
    rules = load_criteria_rules(str(get_settings().cbc_rules_db_path))
    if not rules:
        # Without rules every criterion would look unknown, and a template download empty.
        raise HTTPException(status_code=503, detail="De normen konden niet worden gelezen. Probeer het later opnieuw.")
    return rules


def _replace(conn, current_user: AuthContext, requested, rules: list[dict], source: str) -> list[SavedNormOut]:
    """Validate and save the account's complete set of norm changes."""
    owner_id = current_user.acting_user_id or current_user.user_id
    overrides = validate_norm_overrides(requested, rules)
    replace_norm_overrides(conn, user_id=owner_id, rows=rows_to_save(overrides, rules), updated_by=current_user.user_id)
    log_user_activity(
        conn,
        user_id=owner_id,
        event_type="norms_changed",
        metadata={
            "overrides": [f"{target} / {parameter}" for target, parameter in overrides],
            "source": source,
            **activity_actor_metadata(current_user, owner_id),
        },
    )
    return _saved(conn, owner_id, rules)


@router.get("", response_model=list[SavedNormOut])
def list_saved_norms(user_id: str = Depends(get_user_id)) -> list[SavedNormOut]:
    rules = load_criteria_rules(str(get_settings().cbc_rules_db_path))
    with get_conn() as conn:
        return _saved(conn, user_id, rules)


@router.put("", response_model=list[SavedNormOut])
def save_norms(
    payload: SavedNormsIn,
    current_user: AuthContext = Depends(get_current_user),
) -> list[SavedNormOut]:
    """Replace the account's norm changes; an empty list resets to the defaults."""
    rules = _rules()
    with get_conn() as conn:
        return _replace(conn, current_user, payload.overrides, rules, source="editor")


@router.get("/template")
def download_norm_template(user_id: str = Depends(get_user_id)) -> Response:
    """The Excel template with every criterion and empty own-limit columns."""
    # user_id is unused: the dependency only keeps the download behind sign-in.
    return Response(
        content=write_norm_template(_rules()),
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{DOWNLOAD_NAME}"'},
    )


@router.post("/template", response_model=list[SavedNormOut])
async def upload_norm_template(
    file: UploadFile = File(...),
    current_user: AuthContext = Depends(get_current_user),
) -> list[SavedNormOut]:
    """Replace the account's norm changes with those in a filled-in template (any file name)."""
    content = await file.read(MAX_NORM_TEMPLATE_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Het bestand is leeg.")
    if len(content) > MAX_NORM_TEMPLATE_BYTES:
        raise HTTPException(status_code=413, detail="Het bestand is groter dan 2 MB; gebruik de normen-template van de site.")
    rules = _rules()
    try:
        requested = read_norm_template(content, rules)
    except TemplateError as exc:
        shown = exc.problems[:MAX_PROBLEMS_SHOWN]
        if len(exc.problems) > MAX_PROBLEMS_SHOWN:
            shown.append(f"En nog {len(exc.problems) - MAX_PROBLEMS_SHOWN} andere.")
        raise HTTPException(status_code=422, detail=" ".join(shown)) from exc
    with get_conn() as conn:
        return _replace(conn, current_user, requested, rules, source="template")
