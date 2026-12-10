from __future__ import annotations

from pathlib import Path
import logging
import math
import numbers
import sys

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException

from backend.app.api.deps import get_user_id
from backend.app.core.config import get_settings
from backend.app.database import (
    get_conn,
    list_norm_overrides,
    list_sample_corrections,
    list_samples,
    load_sample_corrections,
    load_sample_scores,
    log_user_activity,
)
from backend.app.services.grain_size import grain_size_status
from backend.app.models import (
    AnalysisDistanceOut,
    AnalysisDistanceRequest,
    AnalysisDataOut,
    AnalysisOut,
    AnalysisRequest,
    CorrectionOut,
    CoverageOut,
    CriterionOut,
    DistanceFeatureOut,
    GrainSizeOut,
    FlagOut,
    PlausibilityOut,
    ProvenanceMergeOut,
    ProvenanceOut,
    RawParameterOut,
    SampleParameterDataOut,
    SampleAnalysisOut,
    ScoredParameterOut,
)


PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

from pipeline.orchestration import build_cbc_input  # noqa: E402
from pipeline.cbc_rules import apply_norm_overrides, evaluate_flags, run_cbc  # noqa: E402
from backend.app.services.norms import load_criteria_rules, saved_norm_overrides  # noqa: E402
from pipeline.plausibility import check_plausibility  # noqa: E402
from pipeline.matcher import TARGET_UNITS  # noqa: E402


router = APIRouter(prefix="/api/analysis", tags=["analysis"])

_DISTANCE_SIGN = {
    "Below Min": -1,
    "Above Max": 1,
    "Above Min": 1,
    "Below Max": -1,
}


def _signed_distance(distance_pct: float | None, direction: str | None) -> float | None:
    if distance_pct is None or pd.isna(distance_pct):
        return None
    sign = _DISTANCE_SIGN.get(direction)
    if sign is None:
        sign = 1 if distance_pct >= 0 else -1
    return sign * abs(float(distance_pct))


def _get_distance_to_pass(value, spec_type=None):
    if value is None:
        return None, None
    if not isinstance(value, tuple) and pd.isna(value):
        return None, None

    if isinstance(value, tuple):
        lower, upper = value
        if lower < 0:
            return lower, "Below Min"
        if upper < 0:
            return upper, "Above Max"
        if abs(lower) <= abs(upper):
            return lower, "Above Min"
        return upper, "Below Max"

    if value < 0:
        if spec_type == "min_only":
            return value, "Below Min"
        if spec_type == "max_only":
            return value, "Above Max"
        return value, "Below"

    if spec_type == "min_only":
        return value, "Above Min"
    if spec_type == "max_only":
        return value, "Below Max"
    return value, "Above"


def _analyse_closest_enhanced(
    data_dict_pct: dict[str, pd.DataFrame],
    data_dict_abs: dict[str, pd.DataFrame],
    data_dict_spec_type: dict[str, pd.DataFrame],
    target_name: str,
    n: int = 20,
    include_passing: bool = True,
    split_by_status: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    all_results = []

    for sample_id in data_dict_pct.keys():
        if target_name not in data_dict_pct[sample_id].columns:
            continue

        df_pct = data_dict_pct[sample_id]
        df_abs = data_dict_abs[sample_id]
        df_spec = data_dict_spec_type[sample_id]

        features_data = []
        for feature in df_pct.index:
            value_pct = df_pct.loc[feature, target_name]
            value_abs = df_abs.loc[feature, target_name]
            spec_type = df_spec.loc[feature, target_name]

            distance_pct, direction = _get_distance_to_pass(value_pct, spec_type)
            distance_abs, _ = _get_distance_to_pass(value_abs, spec_type)

            if distance_pct is None:
                continue

            is_failing = distance_pct < 0
            if is_failing or include_passing:
                features_data.append(
                    {
                        "Sample": sample_id,
                        "Feature": feature,
                        "Distance_to_Pass_Pct": distance_pct,
                        "Distance_to_Pass_Abs": distance_abs,
                        "Direction": direction,
                        "Status": "Failing" if is_failing else "Passing",
                    }
                )

        if features_data:
            df_feat = pd.DataFrame(features_data)
            df_feat["Abs_Distance_Pct"] = df_feat["Distance_to_Pass_Pct"].abs()
            df_feat["Abs_Distance_Abs"] = df_feat["Distance_to_Pass_Abs"].abs()
            df_feat = df_feat.sort_values("Abs_Distance_Pct").head(n)
            all_results.append(df_feat)

    if not all_results:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    individual_df = pd.concat(all_results, ignore_index=True)

    aggregated_df = (
        individual_df.groupby("Feature")
        .agg(
            Samples_Count=("Distance_to_Pass_Pct", "count"),
            Avg_Distance_to_Pass_Pct=("Distance_to_Pass_Pct", "mean"),
            Avg_Distance_to_Pass_Abs=("Distance_to_Pass_Abs", "mean"),
            Avg_Abs_Distance_Pct=("Abs_Distance_Pct", "mean"),
            Avg_Abs_Distance_Abs=("Abs_Distance_Abs", "mean"),
            Direction=(
                "Direction",
                lambda x: x.mode().iloc[0] if len(x.mode()) > 0 else x.iloc[0],
            ),
            Status=(
                "Status",
                lambda x: x.mode().iloc[0] if len(x.mode()) > 0 else x.iloc[0],
            ),
        )
        .reset_index()
    )

    aggregated_df = aggregated_df.sort_values("Avg_Abs_Distance_Pct")
    aggregated_df = aggregated_df[
        [
            "Feature",
            "Samples_Count",
            "Status",
            "Direction",
            "Avg_Distance_to_Pass_Pct",
            "Avg_Abs_Distance_Pct",
            "Avg_Distance_to_Pass_Abs",
            "Avg_Abs_Distance_Abs",
        ]
    ]

    split_df = pd.DataFrame()
    if split_by_status:
        split_df = (
            individual_df.groupby(["Feature", "Status"])
            .agg(
                Count=("Distance_to_Pass_Pct", "count"),
                Avg_Distance_to_Pass_Pct=("Distance_to_Pass_Pct", "mean"),
                Avg_Distance_to_Pass_Abs=("Distance_to_Pass_Abs", "mean"),
                Avg_Abs_Distance_Pct=("Abs_Distance_Pct", "mean"),
                Avg_Abs_Distance_Abs=("Abs_Distance_Abs", "mean"),
                Direction=(
                    "Direction",
                    lambda x: x.mode().iloc[0] if len(x.mode()) > 0 else x.iloc[0],
                ),
            )
            .reset_index()
        )
        split_df = split_df.sort_values(["Feature", "Status"])

    return individual_df, aggregated_df, split_df


def _clean_scores(scores: dict) -> dict[str, float]:
    cleaned: dict[str, float] = {}
    for key, value in scores.items():
        if value is None or pd.isna(value):
            continue
        if isinstance(value, numbers.Real):
            cleaned[str(key)] = float(value)
            continue
        try:
            cleaned[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return cleaned


# ── Score transparency (TRANSPARENCY_API_CONTRACT.md) ───────────────────────
# Display only: which criteria lie behind each score. The scores themselves
# come from run_cbc and nothing here feeds back into them.

logger = logging.getLogger(__name__)

_UPPER_SENTINEL = 999999.0   # run_cbc's "no upper limit"; Min 0 means no lower limit
_MISSING_VALUE = -1.0        # run_cbc's "no value" sentinel


def _json_number(value):
    """A float, or None for missing/NaN; run_cbc's range distances are tuples
    and become [low, high]."""
    if isinstance(value, (tuple, list)):
        return [_json_number(item) for item in value]
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def _mark_corrected(criteria: dict[str, list[CriterionOut]], corrected: dict) -> dict[str, list[CriterionOut]]:
    for items in criteria.values():
        for criterion in items:
            criterion.corrected = criterion.parameter in corrected
    return criteria


def _criteria_breakdown(wide: pd.DataFrame, results: dict, matrices, rules: list[dict]) -> dict[str, list[CriterionOut]]:
    """Per target, the weighted criteria behind its score, read from the
    matrices run_cbc already returns (pass/fail, distance, absolute distance,
    spec type). Same shape as testing_site/server/runner.py score_sample.

    Monitoring only: a failure here is logged and returns no breakdown, so it
    can never cost the user their scores."""
    try:
        scoring_m, dist_m, abs_m, spec_m = matrices
        row = wide.iloc[0]

        def cell(matrix, eig, target):
            try:
                return matrix.at[eig, target]
            except (KeyError, ValueError):
                return None

        criteria: dict[str, list[CriterionOut]] = {name: [] for name in results}
        for h in rules:
            target, eig = h["TargetName"], h["EigName"]
            if target not in criteria:
                continue
            # The value exactly as run_cbc read it from the input row.
            value = _json_number(row[eig]) if eig in wide.columns else None
            if value == _MISSING_VALUE:
                value = None
            passed = _json_number(cell(scoring_m, eig, target))
            spec = cell(spec_m, eig, target)
            lo, hi = h.get("Min"), h.get("Max")
            default_lo, default_hi = h.get("DefaultMin"), h.get("DefaultMax")
            criteria[target].append(CriterionOut(
                parameter=eig,
                value=value,
                unit=h.get("Unit") or TARGET_UNITS.get(eig),
                weight=float(h["Weight"]),
                min=float(lo) if lo is not None and lo > 0 else None,
                max=float(hi) if hi is not None and hi < _UPPER_SENTINEL else None,
                passed=int(passed) if passed is not None and value is not None else -1,
                spec_type=spec if isinstance(spec, str) else None,
                distance_pct=_json_number(cell(dist_m, eig, target)),
                distance_abs=_json_number(cell(abs_m, eig, target)),
                basis=h.get("Basis"),
                norm_text=h.get("NormText"),
                source=h.get("Source"),
                status=h.get("Status"),
                weight_status=h.get("WeightStatus"),
                norm_overridden=bool(h.get("NormOverridden")),
                default_min=float(default_lo) if default_lo is not None and default_lo > 0 else None,
                default_max=float(default_hi) if default_hi is not None and default_hi < _UPPER_SENTINEL else None,
            ))
        return criteria
    except Exception:
        logger.exception("Could not build the criteria breakdown")
        return {}


def _same_number(a, b) -> bool:
    a, b = _json_number(a), _json_number(b)
    return a is not None and b is not None and abs(a - b) <= max(0.01, abs(b) * 1e-3)


def _merge_sources(conn, user_id: str, sample_ids: list[str]) -> dict[str, dict]:
    """For merged samples: both documents' extracted rows and the overlap
    records, so a value can be traced to the report it came from."""
    merged = conn.execute(
        """
        SELECT id, merge_metadata FROM samples
        WHERE user_id = %s AND id = ANY(%s::text[]) AND merge_metadata IS NOT NULL
        """,
        (user_id, sample_ids),
    ).fetchall()
    sources = {}
    for row in merged:
        meta = row["merge_metadata"] or {}
        if not meta.get("supplement_document_id"):
            continue

        def pairs(document_id, sample_id):
            found = conn.execute(
                """
                SELECT parameter, value FROM extracted_parameters
                WHERE user_id = %s AND document_id = %s AND sample_id = %s
                """,
                (user_id, document_id, sample_id),
            ).fetchall()
            return {(str(r["parameter"] or "").lower(), str(r["value"])) for r in found}

        title = conn.execute(
            "SELECT title FROM documents WHERE id = %s AND user_id = %s",
            (meta["supplement_document_id"], user_id),
        ).fetchone()
        sources[row["id"]] = {
            "supplement_document_id": meta["supplement_document_id"],
            "supplement_title": title["title"] if title else None,
            "supplement_pairs": pairs(meta["supplement_document_id"], meta.get("supplement_sample_id")),
            "wbo_pairs": pairs(meta.get("wbo_document_id"), meta.get("wbo_sample_id")),
            "overlaps": meta.get("overlap_params") or [],
        }
    return sources


def _merge_info(row: dict, source: dict) -> tuple[ProvenanceMergeOut | None, bool, dict | None]:
    """(merge note, value came from the supplement report, the overlap record)
    for one diagnostic row. An averaged row carries the mean as its value, so the
    overlap record is what holds the WBO lab's own figure."""
    name = str(row.get("extracted_parameter") or "").lower()
    key = (name, str(row.get("extracted_value")))
    from_supplement = key in source["supplement_pairs"] and key not in source["wbo_pairs"]
    for overlap in source["overlaps"]:
        averaged = overlap.get("resolution") == "averaged"
        mean = None
        if averaged:
            low, high = _json_number(overlap.get("wbo_value")), _json_number(overlap.get("supplement_value"))
            mean = (low + high) / 2 if low is not None and high is not None else None
        same_row = str(overlap.get("param") or "").lower() == name
        if (averaged and _same_number(row.get("extracted_value"), mean)) or (not averaged and same_row):
            return ProvenanceMergeOut(
                resolution="averaged" if averaged else "wbo",
                other_value=overlap.get("supplement_value"),
                other_unit=overlap.get("supplement_unit"),
            ), False, overlap
    if from_supplement:
        return ProvenanceMergeOut(resolution="supplement"), True, None
    return None, False, None


def _load_value_provenance(conn, user_id: str, sample_ids: list[str], scored_rows: list[dict]) -> dict:
    """(sample_id, parameter) -> ProvenanceOut for the scored values shown,
    from value_provenance. A value gets the diagnostic row whose converted value
    matches it; when none does, it gets nothing rather than a guess.

    Monitoring only: any failure is logged and returns {}, and the reads run in
    their own savepoint so a failure cannot affect the caller's connection."""
    try:
        with conn.transaction():
            rows = conn.execute(
                """
                SELECT vp.*, d.title AS document_title
                FROM value_provenance vp
                LEFT JOIN documents d ON d.id = vp.document_id AND d.user_id = vp.user_id
                WHERE vp.user_id = %s AND vp.sample_id = ANY(%s::text[])
                    AND vp.canonical_parameter IS NOT NULL
                ORDER BY vp.id
                """,
                (user_id, sample_ids),
            ).fetchall()
            if not rows:
                return {}
            merge_sources = _merge_sources(conn, user_id, sample_ids)

        candidates: dict[tuple, list[dict]] = {}
        for row in rows:
            candidates.setdefault((row["sample_id"], row["document_id"], row["canonical_parameter"]), []).append(row)

        provenance = {}
        for scored in scored_rows:
            options = candidates.get((scored["sample_id"], scored["document_id"], str(scored["parameter"]))) or []
            match = next((r for r in reversed(options) if _same_number(r["converted_value"], scored.get("value"))), None)
            if match is None:
                continue
            merge, from_supplement, overlap = None, False, None
            source = merge_sources.get(scored["sample_id"])
            if source:
                merge, from_supplement, overlap = _merge_info(match, source)
            averaged = merge is not None and merge.resolution == "averaged"
            provenance[(scored["sample_id"], str(scored["parameter"]))] = ProvenanceOut(
                original_parameter=match["extracted_parameter"],
                original_value=overlap.get("wbo_value") if averaged else match["extracted_value"],
                original_unit=overlap.get("wbo_unit") if averaged else match["extracted_unit"],
                status=match["status"],
                conversion_source=match["conversion_source"],
                calculation_detail=match["calculation_detail"],
                confidence=match["confidence"],
                source_document_id=source["supplement_document_id"] if from_supplement else match["document_id"],
                source_document_title=source["supplement_title"] if from_supplement else match["document_title"],
                merge=merge,
            )
        return provenance
    except Exception:
        logger.exception("Could not load value provenance")
        return {}


@router.post("/data", response_model=AnalysisDataOut)
def analysis_data(
    request: AnalysisRequest,
    user_id: str = Depends(get_user_id),
) -> AnalysisDataOut:
    if not request.sample_ids:
        raise HTTPException(status_code=400, detail="Kies minstens een monster.")

    settings = get_settings()

    with get_conn(settings) as conn:
        sample_meta_by_id = {sample["id"]: sample for sample in list_samples(conn, user_id)}
        sample_ids = [sample_id for sample_id in request.sample_ids if sample_id in sample_meta_by_id]
        if not sample_ids:
            return AnalysisDataOut(samples=[], parameters=[], raw_count=0, scored_count=0)

        scored_rows = conn.execute(
            """
            SELECT DISTINCT ON (sp.sample_id, sp.parameter)
                sp.sample_id,
                sp.document_id,
                d.title AS document_title,
                sp.parameter,
                sp.value,
                sp.updated_at
            FROM scored_parameters sp
            LEFT JOIN documents d
                ON d.id = sp.document_id AND d.user_id = sp.user_id
            WHERE sp.user_id = %s
                AND sp.sample_id = ANY(%s::text[])
            -- the latest non-NULL value, as load_sample_scores combines them
            ORDER BY sp.sample_id, sp.parameter, (sp.value IS NULL), sp.updated_at DESC
            """,
            (user_id, sample_ids),
        ).fetchall()

        raw_rows = conn.execute(
            """
            SELECT
                ep.sample_id,
                ep.document_id,
                d.title AS document_title,
                ep.parameter,
                ep.value,
                ep.unit,
                ep.created_at
            FROM extracted_parameters ep
            LEFT JOIN documents d
                ON d.id = ep.document_id AND d.user_id = ep.user_id
            WHERE ep.user_id = %s
                AND ep.sample_id = ANY(%s::text[])
                AND ep.parameter !~ '^__meta_'
            ORDER BY ep.sample_id, ep.created_at DESC, ep.parameter
            """,
            (user_id, sample_ids),
        ).fetchall()
        provenance = _load_value_provenance(conn, user_id, sample_ids, scored_rows)
        corrections = {
            (row["sample_id"], row["parameter"]): CorrectionOut(**row, unit=TARGET_UNITS.get(row["parameter"]))
            for row in list_sample_corrections(conn, user_id, sample_ids)
        }

    data_by_sample: dict[str, SampleParameterDataOut] = {}
    for sample_id in sample_ids:
        meta = sample_meta_by_id[sample_id]
        data_by_sample[sample_id] = SampleParameterDataOut(
            sample_id=sample_id,
            display_name=meta["display_name"],
            document_titles=meta.get("document_titles", []),
            scored_parameters=[],
            raw_parameters=[],
        )

    parameters = set()
    for row in scored_rows:
        sample_id = row["sample_id"]
        meta = sample_meta_by_id.get(sample_id, {"display_name": sample_id})
        parameters.add(str(row["parameter"]))
        data_by_sample[sample_id].scored_parameters.append(
            ScoredParameterOut(
                sample_id=sample_id,
                display_name=meta["display_name"],
                document_id=row["document_id"],
                document_title=row.get("document_title"),
                parameter=str(row["parameter"]),
                value=row.get("value"),
                unit=TARGET_UNITS.get(str(row["parameter"])),
                updated_at=row["updated_at"],
                provenance=provenance.get((sample_id, str(row["parameter"]))),
                correction=corrections.get((sample_id, str(row["parameter"]))),
            )
        )

    for row in raw_rows:
        sample_id = row["sample_id"]
        meta = sample_meta_by_id.get(sample_id, {"display_name": sample_id})
        data_by_sample[sample_id].raw_parameters.append(
            RawParameterOut(
                sample_id=sample_id,
                display_name=meta["display_name"],
                document_id=row["document_id"],
                document_title=row.get("document_title"),
                parameter=str(row["parameter"]),
                value=row.get("value"),
                unit=row.get("unit"),
                created_at=row["created_at"],
            )
        )

    return AnalysisDataOut(
        samples=list(data_by_sample.values()),
        parameters=sorted(parameters, key=str.lower),
        raw_count=len(raw_rows),
        scored_count=len(scored_rows),
    )


@router.post("", response_model=AnalysisOut)
def run_analysis(
    request: AnalysisRequest,
    user_id: str = Depends(get_user_id),
) -> AnalysisOut:
    if not request.sample_ids:
        raise HTTPException(status_code=400, detail="Kies minstens een monster.")

    settings = get_settings()
    criteria_rules = load_criteria_rules(str(settings.cbc_rules_db_path))

    with get_conn(settings) as conn:
        # The user's saved norm changes apply to every analysis until reset.
        overrides = saved_norm_overrides(list_norm_overrides(conn, user_id), criteria_rules)
        criteria_rules = apply_norm_overrides(criteria_rules, overrides, lambda h: (h["TargetName"], h["EigName"]))
        sample_meta_by_id = {sample["id"]: sample for sample in list_samples(conn, user_id)}
        samples = []
        targets: list[str] = []

        for sample_id in request.sample_ids:
            scores = load_sample_scores(conn, user_id, sample_id)
            if not scores:
                continue

            wide = build_cbc_input(scores, sample_id)
            results, *_rest = run_cbc(wide, str(settings.cbc_rules_db_path), norm_overrides=overrides)
            coverage = _rest[-1] if _rest else {}
            flags = evaluate_flags(wide, str(settings.cbc_rules_db_path))
            if not targets:
                targets = list(results.keys())
            meta = sample_meta_by_id.get(sample_id, {"display_name": sample_id})
            samples.append(
                SampleAnalysisOut(
                    sample_id=sample_id,
                    display_name=meta["display_name"],
                    scores=_clean_scores(results),
                    coverage={
                        name: CoverageOut(
                            fraction=round(float(c["fraction"]), 4),
                            criteria_present=int(c["criteria_present"]),
                            criteria_total=int(c["criteria_total"]),
                        )
                        for name, c in (coverage or {}).items()
                    },
                    flags={name: FlagOut(**f) for name, f in flags.items()},
                    criteria=_mark_corrected(
                        _criteria_breakdown(wide, results, _rest[:4], criteria_rules),
                        load_sample_corrections(conn, user_id, [sample_id]).get(sample_id, {}),
                    ),
                    grain_size=GrainSizeOut(**grain_size_status(scores)),
                    plausibility=[PlausibilityOut(**w) for w in check_plausibility(scores)],
                )
            )

        log_user_activity(
            conn,
            user_id=user_id,
            event_type="analysis",
            metadata={
                "sample_ids": request.sample_ids,
                "sample_count": len(samples),
                "norm_overrides": len(overrides),
            },
        )

    return AnalysisOut(samples=samples, targets=targets)


@router.post("/closest", response_model=AnalysisDistanceOut)
def analysis_closest(
    request: AnalysisDistanceRequest,
    user_id: str = Depends(get_user_id),
) -> AnalysisDistanceOut:
    if not request.sample_ids:
        raise HTTPException(status_code=400, detail="Kies minstens een monster.")

    target = request.target.strip()
    if not target:
        raise HTTPException(status_code=400, detail="Kies een gebruiksdoel.")

    settings = get_settings()
    distance_dicts: dict[str, pd.DataFrame] = {}
    abs_distance_dicts: dict[str, pd.DataFrame] = {}
    spec_type_dicts: dict[str, pd.DataFrame] = {}

    with get_conn(settings) as conn:
        overrides = saved_norm_overrides(
            list_norm_overrides(conn, user_id), load_criteria_rules(str(settings.cbc_rules_db_path)),
        )
        for sample_id in request.sample_ids:
            scores = load_sample_scores(conn, user_id, sample_id)
            if not scores:
                continue
            wide = build_cbc_input(scores, sample_id)
            _, _, dist_mat, abs_dist_mat, spec_mat, _cov = run_cbc(
                wide,
                str(settings.cbc_rules_db_path),
                norm_overrides=overrides,
            )
            if dist_mat.empty:
                continue
            distance_dicts[sample_id] = dist_mat
            abs_distance_dicts[sample_id] = abs_dist_mat
            spec_type_dicts[sample_id] = spec_mat

    if not distance_dicts:
        return AnalysisDistanceOut(target=target, order=[], features=[])

    _, aggregated_df, split_df = _analyse_closest_enhanced(
        distance_dicts,
        abs_distance_dicts,
        spec_type_dicts,
        target_name=target,
        n=20,
        include_passing=True,
        split_by_status=True,
    )

    if aggregated_df.empty or split_df.empty:
        return AnalysisDistanceOut(target=target, order=[], features=[])

    top_features = aggregated_df.head(15)["Feature"].tolist()
    filtered = split_df[split_df["Feature"].isin(top_features)]
    features: list[DistanceFeatureOut] = []
    for _, row in filtered.iterrows():
        signed_distance = _signed_distance(
            row["Avg_Distance_to_Pass_Pct"], row.get("Direction")
        )
        if signed_distance is None:
            continue
        features.append(
            DistanceFeatureOut(
                feature=str(row["Feature"]),
                status=str(row["Status"]),
                direction=str(row.get("Direction")) if row.get("Direction") else None,
                count=int(row.get("Count", 0)),
                distance_pct=float(signed_distance),
                abs_distance_pct=float(row.get("Avg_Abs_Distance_Pct", 0))
                if row.get("Avg_Abs_Distance_Pct") is not None
                else None,
            )
        )

    return AnalysisDistanceOut(target=target, order=top_features, features=features)
