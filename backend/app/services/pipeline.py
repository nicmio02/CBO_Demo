from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sys
import inspect
import time
import traceback

import pandas as pd

from backend.app.core.config import get_settings
from backend.app.core.last_error import record_error
from backend.app.services.ai_checks import schedule_document_check
from backend.app.services.merger_service import pair_after_document_change
from backend.app.services.sample_identity import lab_sample_name, resolve_sample_ids
from backend.app.database import (
    clear_document_analysis,
    sweep_orphan_samples,
    get_conn,
    get_document,
    finish_run,
    load_sample_corrections,
    record_event,
    replace_extracted_parameters,
    replace_value_provenance,
    start_run,
    update_document_status,
    update_job,
    update_run_summary,
    upsert_sample_scores,
    utc_now,
)


PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

from pipeline import matcher  # noqa: E402
from pipeline.orchestration import (  # noqa: E402
    iter_sample_inputs,
    match_min_confidence,
)
from pipeline.manual_input import read_template  # noqa: E402
from pipeline.smart_parser_two_pass import process_generic_report  # noqa: E402


def _rows_from_dataframe(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    return df.to_dict(orient="records")


def update_message(job_id: str, user_id: str, progress: int, message: str) -> None:
    with get_conn(get_settings()) as conn:
        update_job(
            conn,
            user_id=user_id,
            job_id=job_id,
            progress=progress,
            message=message,
        )


def _safe_record_event(run_id: str | None, stage: str, event_type: str, label: str, metadata: dict | None = None, duration_ms: float | int | None = None) -> None:
    if not run_id:
        return
    try:
        with get_conn(get_settings()) as conn:
            record_event(
                conn,
                run_id=run_id,
                stage=stage,
                event_type=event_type,
                label=label,
                metadata=metadata or {},
                duration_ms=None if duration_ms is None else int(duration_ms),
                started_at=utc_now() if duration_ms is not None else None,
                finished_at=utc_now() if duration_ms is not None else None,
            )
    except Exception:
        # Monitoring must never break document processing.
        pass


@contextmanager
def _timed_event(run_id: str | None, stage: str, label: str, metadata: dict | None = None):
    started_at = utc_now()
    started = time.perf_counter()
    try:
        yield
    except Exception as exc:
        _safe_record_event(
            run_id,
            stage,
            "error",
            label,
            {**(metadata or {}), "error": str(exc)},
            (time.perf_counter() - started) * 1000,
        )
        raise
    else:
        if not run_id:
            return
        try:
            with get_conn(get_settings()) as conn:
                record_event(
                    conn,
                    run_id=run_id,
                    stage=stage,
                    event_type="duration",
                    label=label,
                    metadata=metadata or {},
                    started_at=started_at,
                    finished_at=utc_now(),
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
        except Exception:
            pass


def _parser_telemetry(run_id: str | None):
    def _record(stage: str, event_type: str, label: str, metadata: dict | None = None, duration_ms: float | None = None) -> None:
        _safe_record_event(run_id, stage, event_type, label, metadata, duration_ms)

    return _record


# Why a document gave no values. The frontend translates these exact strings
# (i18n.js, translateJobMessage) and shows them on the document card.
NO_VALUES_SCANNED = "Geen waarden: gescand document of afbeelding. Upload de originele PDF van het lab."
NO_VALUES_NOT_A_LAB_REPORT = "Geen waarden: geen labrapport in een ondersteund formaat."
NO_VALUES_UNREADABLE = "Geen waarden: de tabellen in dit labrapport konden niet worden gelezen."
NO_VALUES_TEMPLATE = "Geen monsters gevonden, document afgerond"


def no_values_message(events: list[dict]) -> str:
    """The reason a PDF gave no values, read from the parser's telemetry.

    OCR pages count as scanned whenever there are any: their text is not read,
    so they are the likely place of the results. Pages that are only an image
    count when no lab was recognised in the text (a consultant's report whose
    certificates are pasted in as pictures) or when they are half the
    document; a readable lab report with a few maps is not a scan.
    """
    def last(stage: str) -> dict:
        for event in reversed(events):
            if event.get("stage") == stage:
                return event.get("metadata") or {}
        return {}

    scan = last("scan_check")
    page_count = last("pdf_read").get("page_count") or 0
    image_pages = len(scan.get("image_pages") or [])
    lab_format = last("format_detection").get("format")
    no_lab = lab_format in (None, "unknown", "invalid")
    if (lab_format == "invalid" or scan.get("ocr_pages") or (no_lab and image_pages)
            or (page_count and 2 * image_pages >= page_count)):
        return NO_VALUES_SCANNED
    if no_lab:
        return NO_VALUES_NOT_A_LAB_REPORT
    return NO_VALUES_UNREADABLE


def _extract_route(events: list[dict], stage: str, fallback: str | None = None) -> str | None:
    for event in reversed(events):
        if event.get("stage") == stage and event.get("event_type") == "route":
            return event.get("label") or fallback
    return fallback


def _match_parameters(
    extracted: list[dict],
    *,
    min_confidence: float,
    corrections: dict[str, float] | None = None,
) -> pd.DataFrame:
    signature = inspect.signature(matcher.match_parameters)
    parameters = signature.parameters
    accepts_kwargs = any(
        param.kind == inspect.Parameter.VAR_KEYWORD for param in parameters.values()
    )
    kwargs = {}
    if accepts_kwargs or "min_confidence" in parameters:
        kwargs["min_confidence"] = min_confidence
    if accepts_kwargs or "diagnostic" in parameters:
        kwargs["diagnostic"] = True
    if corrections and (accepts_kwargs or "corrections" in parameters):
        kwargs["corrections"] = corrections
    return matcher.match_parameters(extracted, **kwargs)


def process_document_job(job_id: str, user_id: str, document_id: str) -> None:
    settings = get_settings()
    run_id: str | None = None
    telemetry_events: list[dict] = []
    run_summary: dict = {
        "document_id": document_id,
        "sample_summaries": [],
        "api_key_present": bool(settings.gemini_key),
    }

    def remember_event(stage: str, event_type: str, label: str, metadata: dict | None = None, duration_ms: float | None = None) -> None:
        telemetry_events.append(
            {
                "stage": stage,
                "event_type": event_type,
                "label": label,
                "metadata": metadata or {},
                "duration_ms": None if duration_ms is None else int(duration_ms),
            }
        )

    try:
        with get_conn(settings) as conn:
            document = get_document(conn, user_id, document_id)
            if not document:
                update_job(
                    conn,
                    user_id=user_id,
                    job_id=job_id,
                    status="failed",
                    progress=100,
                    message="Document niet gevonden",
                    error="Document record was not found.",
                    finished=True,
                )
                return

            try:
                run = start_run(conn, job_id=job_id, document_id=document_id, user_id=user_id)
                run_id = run.get("id")
            except Exception:
                run_id = None

            update_document_status(conn, user_id, document_id, "processing")
            document_title = (document.get("title") or document.get("original_name") or "").strip()
            selected_pages = document.get("selected_pages") or []
            run_summary.update(
                {
                    "document_title": document_title,
                    "original_name": document.get("original_name"),
                    "file_size": document.get("file_size"),
                    "project_id": document.get("project_id"),
                    "selected_pages": selected_pages,
                }
            )
            update_job(
                conn,
                user_id=user_id,
                job_id=job_id,
                status="running",
                progress=5,
                message="PDF wordt voorbereid",
                started=True,
            )

        if settings.gemini_key:
            os.environ.setdefault("GEMINI_KEY", settings.gemini_key)

        _safe_record_event(
            run_id,
            "pdf_prepare",
            "count",
            "PDF prepared",
            {
                "document_id": document_id,
                "title": run_summary.get("document_title"),
                "file_size": run_summary.get("file_size"),
                "project_id": run_summary.get("project_id"),
                "selected_pages": run_summary.get("selected_pages"),
            },
        )
        update_message(job_id, user_id, 15, "Documentstructuur wordt herkend")
        parser_recorder = _parser_telemetry(run_id)

        def parser_telemetry(stage: str, event_type: str, label: str, metadata: dict | None = None, duration_ms: float | None = None) -> None:
            remember_event(stage, event_type, label, metadata, duration_ms)
            parser_recorder(stage, event_type, label, metadata, duration_ms)

        is_template = document.get("source_type") == "template"
        with _timed_event(run_id, "extraction", "Full extraction"):
            if is_template:
                # Hand-entered values: no PDF parsing, the rows come straight
                # from the workbook in the parser's shape.
                extracted_df = read_template(Path(document["stored_path"]).expanduser().read_bytes())
            else:
                extracted_df = process_generic_report(
                    document["stored_path"],
                    api_key=settings.gemini_key or None,
                    telemetry=parser_telemetry,
                    selected_pages=run_summary.get("selected_pages") or None,
                )
        # The lab's sample names become stored ids for this document's project:
        # the same name in another project is a separate sample. Resolved before
        # the old links are cleared below, so a reprocess reuses its samples.
        if not extracted_df.empty:
            with get_conn(settings) as conn:
                stored_ids = resolve_sample_ids(
                    conn,
                    user_id=user_id,
                    document_id=document_id,
                    project_id=document.get("project_id"),
                    lab_names=extracted_df["sample_id"].astype(str).unique(),
                )
            extracted_df = extracted_df.assign(
                sample_id=extracted_df["sample_id"].astype(str).map(lambda name: stored_ids.get(name, name))
            )
        extracted_rows = _rows_from_dataframe(extracted_df)
        run_summary.update(
            {
                "parser_route": _extract_route(telemetry_events, "parser_route"),
                # Every certificate's route; parser_route keeps only the last.
                "parser_routes": [
                    event.get("label")
                    for event in telemetry_events
                    if event.get("stage") == "parser_route" and event.get("event_type") == "route"
                ],
                "extracted_row_count": len(extracted_rows),
                "sample_count": int(extracted_df["sample_id"].nunique()) if not extracted_df.empty else 0,
                "unique_parameter_count": int(extracted_df["parameter"].nunique()) if not extracted_df.empty else 0,
            }
        )

        with get_conn(settings) as conn:
            with _timed_event(run_id, "db_write", "Persist extracted parameters", {"row_count": len(extracted_rows)}):
                # Merged samples built from this document lose their scores
                # and links here; pairing the project below rebuilds them.
                detached_sample_ids = clear_document_analysis(
                    conn,
                    user_id=user_id,
                    document_id=document_id,
                )
                replace_extracted_parameters(
                    conn,
                    user_id=user_id,
                    document_id=document_id,
                    rows=extracted_rows,
                )
            update_job(
                conn,
                user_id=user_id,
                job_id=job_id,
                progress=50,
                message=f"{len(extracted_rows)} extractieregels opgeslagen",
            )

        # Advice for the admin only, on its own thread; never changes a value.
        # A template has no PDF to compare against.
        if not is_template:
            schedule_document_check(
                user_id=user_id,
                document_id=document_id,
                run_id=run_id,
                stored_path=document["stored_path"],
                selected_pages=run_summary.get("selected_pages") or None,
                parser_routes=run_summary["parser_routes"],
                extracted_rows=extracted_rows,
            )

        if extracted_df.empty:
            with get_conn(settings) as conn:
                run_summary["pairing"] = pair_after_document_change(
                    conn, user_id=user_id, document_ids=[document_id],
                    project_ids=[document.get("project_id")],
                )
                sweep_orphan_samples(
                    conn, user_id=user_id, sample_ids=detached_sample_ids,
                )
                update_document_status(conn, user_id, document_id, "processed")
                update_job(
                    conn,
                    user_id=user_id,
                    job_id=job_id,
                    status="completed",
                    progress=100,
                    message=NO_VALUES_TEMPLATE if is_template else no_values_message(telemetry_events),
                    finished=True,
                )
                if run_id:
                    finish_run(
                        conn,
                        run_id=run_id,
                        status="completed",
                        summary=run_summary,
                        parser_route=run_summary.get("parser_route"),
                    )
            return

        sample_inputs = list(iter_sample_inputs(extracted_df))
        total = max(len(sample_inputs), 1)
        min_confidence = match_min_confidence()
        with get_conn(settings) as conn:
            corrections = load_sample_corrections(conn, user_id, [sid for sid, _ in sample_inputs])

        for index, (sample_id, extracted_list) in enumerate(sample_inputs, start=1):
            progress = 60 + int((index / total) * 32)
            update_message(
                job_id,
                user_id,
                progress,
                f"Monster {index}/{total} wordt gematcht",
            )
            sample_started = time.perf_counter()
            scoring_result = _match_parameters(
                extracted_list,
                min_confidence=min_confidence,
                corrections=corrections.get(sample_id),
            )
            diagnostic_df = None
            scoring_df = scoring_result
            if isinstance(scoring_result, tuple):
                diagnostic_df, scoring_df = scoring_result
            match_duration_ms = int((time.perf_counter() - sample_started) * 1000)

            matched_count = 0
            if not scoring_df.empty:
                matched_count = int((scoring_df.iloc[0] != -1).sum())
                update_message(
                    job_id,
                    user_id,
                    progress,
                    f"Monster {index}/{total} gematcht ({matched_count} parameters)",
                )
            conversion_sources = []
            if diagnostic_df is not None and not diagnostic_df.empty and "conversion_source" in diagnostic_df:
                conversion_sources = sorted(
                    str(value)
                    for value in diagnostic_df["conversion_source"].dropna().unique()
                    if str(value)
                )
            sample_route = "matcher_alias_plus_gemini" if "ai" in conversion_sources else "matcher_alias_only"
            if diagnostic_df is None:
                sample_route = "matcher_unknown"
            run_summary["sample_summaries"].append(
                {
                    "sample_id": sample_id,
                    "input_rows": len(extracted_list),
                    "matched_count": matched_count,
                    "duration_ms": match_duration_ms,
                    "route": sample_route,
                    "conversion_sources": conversion_sources,
                }
            )
            _safe_record_event(
                run_id,
                "sample_matching",
                "route",
                sample_route,
                {
                    "sample_id": sample_id,
                    "input_rows": len(extracted_list),
                    "matched_count": matched_count,
                    "conversion_sources": conversion_sources,
                },
                match_duration_ms,
            )

            with get_conn(settings) as conn:
                display_name = lab_sample_name(str(sample_id))
                with _timed_event(run_id, "db_write", "Persist sample scores", {"sample_id": sample_id, "matched_count": matched_count}):
                    upsert_sample_scores(
                        conn,
                        user_id=user_id,
                        document_id=document_id,
                        sample_id=sample_id,
                        display_name=display_name,
                        scoring_df=scoring_df,
                    )
                replace_value_provenance(
                    conn, user_id=user_id, document_id=document_id,
                    sample_id=sample_id, diagnostic_df=diagnostic_df,
                )

        # Pair the document's project: new reports pair with their partners,
        # and merges this document is part of (cleared above) are rebuilt.
        update_message(job_id, user_id, 94, "Rapporten worden gekoppeld")
        with get_conn(settings) as conn, _timed_event(run_id, "pairing", "Pair project reports"):
            run_summary["pairing"] = pair_after_document_change(
                conn, user_id=user_id, document_ids=[document_id],
                project_ids=[document.get("project_id")],
            )

        # Sweep now, not during the clear: samples that came back keep their
        # display_name, project, group and merge state; ones that genuinely
        # vanished from the document are removed. Scoped to what this document
        # detached, so another document's samples are never touched.
        with get_conn(settings) as conn:
            removed = sweep_orphan_samples(
                conn, user_id=user_id, sample_ids=detached_sample_ids,
            )
            if removed:
                print(f"Document {document_id}: swept {removed} sample(s) no longer present")

        with get_conn(settings) as conn:
            update_document_status(conn, user_id, document_id, "processed")
            update_job(
                conn,
                user_id=user_id,
                job_id=job_id,
                status="completed",
                progress=100,
                message=f"{len(sample_inputs)} {'monster' if len(sample_inputs) == 1 else 'monsters'} verwerkt",
                finished=True,
            )
            matcher_routes = {
                item.get("route")
                for item in run_summary.get("sample_summaries", [])
                if item.get("route")
            }
            matcher_route = (
                "matcher_alias_plus_gemini"
                if "matcher_alias_plus_gemini" in matcher_routes
                else "matcher_alias_only"
                if "matcher_alias_only" in matcher_routes
                else None
            )
            run_summary["matcher_route"] = matcher_route
            run_summary["total_matched_count"] = sum(
                int(item.get("matched_count") or 0)
                for item in run_summary.get("sample_summaries", [])
            )
            if run_id:
                update_run_summary(
                    conn,
                    run_id=run_id,
                    summary=run_summary,
                    parser_route=run_summary.get("parser_route"),
                    matcher_route=matcher_route,
                )
                finish_run(
                    conn,
                    run_id=run_id,
                    status="completed",
                    summary=run_summary,
                    parser_route=run_summary.get("parser_route"),
                    matcher_route=matcher_route,
                )

    except Exception as exc:
        # processing_jobs.error is served verbatim to the user through /api/jobs/{id},
        # so the traceback only goes in there during development. Otherwise it is
        # logged and kept in last_error, and the job carries a quotable id.
        tb_text = traceback.format_exc()
        print(f"Document job {job_id} failed:\n{tb_text}")
        error_id = record_error(
            error=exc,
            traceback_text=tb_text,
            path=f"job:{job_id}",
            method="WORKER",
        )
        if settings.environment == "development":
            job_error = f"[{error_id}] {exc}\n{tb_text}"
        else:
            job_error = (
                "Er is een onverwachte fout opgetreden tijdens de verwerking. "
                f"Vermeld foutcode {error_id} bij het melden van dit probleem."
            )
        with get_conn(settings) as conn:
            update_document_status(conn, user_id, document_id, "failed")
            update_job(
                conn,
                user_id=user_id,
                job_id=job_id,
                status="failed",
                progress=100,
                message="Verwerking mislukt",
                error=job_error,
                finished=True,
            )
            if run_id:
                run_summary["error"] = str(exc)
                finish_run(
                    conn,
                    run_id=run_id,
                    status="failed",
                    summary=run_summary,
                    parser_route=run_summary.get("parser_route"),
                    matcher_route=run_summary.get("matcher_route"),
                )
