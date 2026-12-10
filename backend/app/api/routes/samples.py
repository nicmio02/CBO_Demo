import math

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.app.api.deps import AuthContext, get_current_user
from backend.app.database import (
    delete_sample_correction,
    delete_sample_for_user,
    get_conn,
    get_project_for_user,
    get_sample_group_for_user,
    list_sample_corrections,
    list_samples,
    load_sample_scores,
    log_user_activity,
    samples_hidden_by_merges,
    update_sample_display_name,
    update_samples_project,
    upsert_sample_correction,
)
from backend.app.models import CorrectionIn, CorrectionOut, SampleOut, SampleProjectUpdate, SampleUpdate
from backend.app.models import GrainSizeOut
from backend.app.services.grain_size import GRAIN_SIZE_PARAMETERS, grain_size_status
from backend.app.services.merger_service import rescore_sample, separate_merged_sample
from pipeline.orchestration import combine_stored_scores
from pipeline.FeatureList import REQUIRED_COLS
from pipeline.matcher import TARGET_UNITS


router = APIRouter(prefix="/api/samples", tags=["samples"])


def _listed_samples(conn, user_id: str) -> list[SampleOut]:
    """The samples the analysis page lists: document-level samples that an
    approved merge replaces are left out (they stay under their documents)."""
    hidden = samples_hidden_by_merges(conn, user_id)
    return [SampleOut(**sample) for sample in list_samples(conn, user_id) if sample["id"] not in hidden]


@router.get("", response_model=list[SampleOut])
def list_user_samples(current_user: AuthContext = Depends(get_current_user)) -> list[SampleOut]:
    with get_conn() as conn:
        user_id = current_user.acting_user_id or current_user.user_id
        return _listed_samples(conn, user_id)


@router.get("/grain-size", response_model=dict[str, GrainSizeOut])
def list_grain_size_status(current_user: AuthContext = Depends(get_current_user)) -> dict[str, GrainSizeOut]:
    """Per listed sample, whether it has a complete grain-size distribution,
    for the warning in the sample picker. Monitoring only; one query over the
    grain-size parameters, combined as load_sample_scores combines them."""
    with get_conn() as conn:
        user_id = current_user.acting_user_id or current_user.user_id
        sample_ids = [sample.id for sample in _listed_samples(conn, user_id)]
        rows = conn.execute(
            """
            SELECT sample_id, parameter, value FROM scored_parameters
            WHERE user_id = %s AND sample_id = ANY(%s::text[]) AND parameter = ANY(%s::text[])
            ORDER BY updated_at ASC
            """,
            (user_id, sample_ids, list(GRAIN_SIZE_PARAMETERS)),
        ).fetchall()
    rows_by_sample: dict[str, list[dict]] = {sample_id: [] for sample_id in sample_ids}
    for row in rows:
        rows_by_sample[row["sample_id"]].append(row)
    return {
        sample_id: GrainSizeOut(**grain_size_status(combine_stored_scores(sample_rows)))
        for sample_id, sample_rows in rows_by_sample.items()
    }


@router.patch("/projects", response_model=list[SampleOut])
def update_user_samples_project(
    payload: SampleProjectUpdate,
    current_user: AuthContext = Depends(get_current_user),
) -> list[SampleOut]:
    sample_ids = []
    seen_ids = set()
    for sample_id in payload.sample_ids:
        value = str(sample_id or "").strip()
        if not value or value in seen_ids:
            continue
        seen_ids.add(value)
        sample_ids.append(value)

    if not sample_ids:
        raise HTTPException(status_code=400, detail="Selecteer minimaal een monster.")

    project_id = str(payload.project_id or "").strip() or None
    sample_group_id = str(payload.sample_group_id or "").strip() or None
    user_id = current_user.acting_user_id or current_user.user_id

    with get_conn() as conn:
        if project_id:
            project = get_project_for_user(
                conn,
                user_id=user_id,
                project_id=project_id,
                is_admin=current_user.is_admin and not current_user.acting_user_id,
            )
            if not project:
                raise HTTPException(status_code=404, detail="Project niet gevonden.")
        if sample_group_id:
            if not project_id:
                raise HTTPException(status_code=400, detail="Kies eerst een project.")
            sample_group = get_sample_group_for_user(
                conn,
                user_id=user_id,
                sample_group_id=sample_group_id,
                project_id=project_id,
                is_admin=current_user.is_admin and not current_user.acting_user_id,
            )
            if not sample_group:
                raise HTTPException(status_code=404, detail="Steekproef niet gevonden.")
        update_samples_project(
            conn,
            user_id=user_id,
            sample_ids=sample_ids,
            project_id=project_id,
            sample_group_id=sample_group_id,
        )
        return _listed_samples(conn, user_id)


@router.delete("/{sample_id}", status_code=204)
def delete_user_sample(
    sample_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> None:
    user_id = current_user.acting_user_id or current_user.user_id
    with get_conn() as conn:
        # A merged sample would come back on the next pairing; deleting it
        # keeps its two reports apart instead.
        if separate_merged_sample(conn, user_id=user_id, sample_id=sample_id):
            return
        deleted = delete_sample_for_user(conn, user_id=user_id, sample_id=sample_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Monster niet gevonden.")


@router.patch("/{sample_id}", response_model=SampleOut)
def update_user_sample(
    sample_id: str,
    payload: SampleUpdate,
    current_user: AuthContext = Depends(get_current_user),
) -> SampleOut:
    display_name = str(payload.display_name or "").strip()
    if not display_name:
        raise HTTPException(status_code=400, detail="Monsternaam is verplicht.")

    user_id = current_user.acting_user_id or current_user.user_id
    with get_conn() as conn:
        sample = update_sample_display_name(
            conn,
            user_id=user_id,
            sample_id=sample_id,
            display_name=display_name,
        )
        if not sample:
            raise HTTPException(status_code=404, detail="Monster niet gevonden.")
        return SampleOut(**sample)


# ── Value corrections ───────────────────────────────────────────────────────

def _require_sample(conn, user_id: str, sample_id: str) -> None:
    if not conn.execute(
        "SELECT 1 FROM samples WHERE user_id = %s AND id = %s", (user_id, sample_id),
    ).fetchone():
        raise HTTPException(status_code=404, detail="Monster niet gevonden.")


def _corrections_out(conn, user_id: str, sample_id: str) -> list[CorrectionOut]:
    return [
        CorrectionOut(**row, unit=TARGET_UNITS.get(row["parameter"]))
        for row in list_sample_corrections(conn, user_id, [sample_id])
    ]


def _rescore(conn, user_id: str, sample_id: str) -> None:
    if not rescore_sample(conn, user_id=user_id, sample_id=sample_id):
        raise HTTPException(
            status_code=500,
            detail="De correctie is opgeslagen, maar het monster kon niet opnieuw worden gescoord.",
        )


@router.get("/{sample_id}/corrections", response_model=list[CorrectionOut])
def list_corrections(
    sample_id: str,
    current_user: AuthContext = Depends(get_current_user),
) -> list[CorrectionOut]:
    user_id = current_user.acting_user_id or current_user.user_id
    with get_conn() as conn:
        _require_sample(conn, user_id, sample_id)
        return _corrections_out(conn, user_id, sample_id)


@router.put("/{sample_id}/corrections", response_model=list[CorrectionOut])
def set_correction(
    sample_id: str,
    payload: CorrectionIn,
    current_user: AuthContext = Depends(get_current_user),
) -> list[CorrectionOut]:
    """Correct (or add) one parameter's value and score the sample again. The
    correction keeps applying on every later reprocess until it is removed."""
    if payload.parameter not in REQUIRED_COLS:
        raise HTTPException(status_code=400, detail=f"Onbekende parameter: {payload.parameter}")
    if not math.isfinite(payload.value):
        raise HTTPException(status_code=400, detail="De waarde moet een getal zijn.")
    user_id = current_user.acting_user_id or current_user.user_id
    with get_conn() as conn:
        _require_sample(conn, user_id, sample_id)
        original = load_sample_scores(conn, user_id, sample_id).get(payload.parameter)
        upsert_sample_correction(
            conn, user_id=user_id, sample_id=sample_id, parameter=payload.parameter,
            value=payload.value, original_value=original,
            note=(payload.note or "").strip() or None, created_by=current_user.user_id,
        )
        log_user_activity(conn, user_id=user_id, event_type="value_correction", metadata={
            "sample_id": sample_id, "parameter": payload.parameter, "value": payload.value,
            "original_value": original, "by": current_user.user_id,
        })
        _rescore(conn, user_id, sample_id)
        return _corrections_out(conn, user_id, sample_id)


@router.delete("/{sample_id}/corrections", response_model=list[CorrectionOut])
def remove_correction(
    sample_id: str,
    parameter: str = Query(...),
    current_user: AuthContext = Depends(get_current_user),
) -> list[CorrectionOut]:
    """Remove a correction; the sample is scored on the report's value again."""
    user_id = current_user.acting_user_id or current_user.user_id
    with get_conn() as conn:
        _require_sample(conn, user_id, sample_id)
        if not delete_sample_correction(conn, user_id=user_id, sample_id=sample_id, parameter=parameter):
            raise HTTPException(status_code=404, detail="Geen correctie voor deze parameter.")
        log_user_activity(conn, user_id=user_id, event_type="value_correction_removed", metadata={
            "sample_id": sample_id, "parameter": parameter, "by": current_user.user_id,
        })
        _rescore(conn, user_id, sample_id)
        return _corrections_out(conn, user_id, sample_id)
