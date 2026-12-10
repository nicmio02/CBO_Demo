import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { FilterSelect, Icon } from "./components";
import { getDocumentFileBlob, removeCorrection, setCorrection } from "./api";
import { DEFAULT_LANGUAGE, createTranslator, getLocale } from "./i18n";
import { formatParameterName, formatValue, truncateMiddle, UI_TEXT_LIMITS } from "./utils";
import {
  describeConversion,
  describeLabDisagreement,
  describePlausibility,
  formatCoverageCount,
  formatNorm,
  formatNormGap,
  getCriteria,
  getMethodNote,
  getPlausibilityWarnings,
  hasNoMeasuredCriteria,
  indexPlausibility,
  indexScoredRows,
  isLowCoverage,
  measuredScore,
  METHOD_NOTE_PARAMETERS,
  provenanceFor,
  splitCriteria,
} from "./transparency";

// Side panel answering "how did this score come about?" for one target and one
// sample: how many criteria counted, each criterion's value, norm, weight and
// verdict, which criteria had no value, and how each value was calculated.
// The per-criterion and provenance parts appear only when the API sends them
// (TRANSPARENCY_API_CONTRACT.md); without them it shows the sample's measured
// values, which are the inputs to every score.

// null (no score, or no measured criterion; see measuredScore) shows as "–".
function formatScore(value, language) {
  if (value == null) {
    return "–";
  }
  const numeric = Math.max(0, Math.min(Number(value) || 0, 1));
  return numeric.toLocaleString(getLocale(language), { style: "percent", maximumFractionDigits: 0 });
}

async function openDocument(documentId) {
  const newWindow = window.open("", "_blank");
  if (newWindow) {
    newWindow.opener = null;
  }
  try {
    const url = URL.createObjectURL(await getDocumentFileBlob(documentId));
    if (newWindow) {
      newWindow.location.href = url;
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  } catch {
    newWindow?.close();
  }
}

const RESULT_GLYPH = { pass: "✓", fail: "✗", unscored: "–", missing: "–" };

function ResultBadge({ result, t }) {
  return (
    <span className={`criterion-result is-${result}`}>
      <span aria-hidden="true">{RESULT_GLYPH[result]}</span> {t(`transparency.result.${result}`)}
    </span>
  );
}

function Provenance({ row, language, t }) {
  const provenance = provenanceFor(row);
  if (!provenance) {
    return null;
  }
  const conversion = describeConversion(row, language);
  const sourceTitle = provenance.source_document_title || row.document_title;
  const sourceId = provenance.source_document_id || row.document_id;
  // Unknown conversion sources are shown as sent rather than as a raw i18n key;
  // "derived:<name>" shares the "derived" label.
  const viaKey = `transparency.provenance.via.${String(provenance.conversion_source).split(":")[0]}`;
  const via = t(viaKey) === viaKey ? provenance.conversion_source : t(viaKey);
  // Values the matcher computed itself carry a "[computed] ..." row label
  // instead of a lab row; they are explained by their calculation.
  const isComputed = String(provenance.original_parameter || "").startsWith("[computed]");
  return (
    <dl className="value-provenance">
      {isComputed ? (
        <>
          <dt>{t("transparency.provenance.computed")}</dt>
          <dd>{conversion.scored}</dd>
        </>
      ) : provenance.original_parameter || conversion.original ? (
        <>
          <dt>{t("transparency.provenance.labRow")}</dt>
          <dd>
            {provenance.original_parameter ? <q>{provenance.original_parameter}</q> : null}
            {conversion.original ? ` ${conversion.original}` : null}
            {conversion.original && conversion.changed ? ` → ${conversion.scored}` : null}
          </dd>
        </>
      ) : null}
      {provenance.calculation_detail ? (
        <>
          <dt>{t("transparency.provenance.calculation")}</dt>
          <dd className="value-provenance-formula">{provenance.calculation_detail}</dd>
        </>
      ) : null}
      {provenance.conversion_source ? (
        <>
          <dt>{t("transparency.provenance.recognised")}</dt>
          <dd>{via}</dd>
        </>
      ) : null}
      {provenance.merge ? (
        <>
          <dt>{t("transparency.provenance.merge")}</dt>
          <dd>
            {t(`transparency.provenance.mergeResolution.${provenance.merge.resolution}`, {
              other: [formatValue(provenance.merge.other_value, language), provenance.merge.other_unit]
                .filter(Boolean)
                .join(" "),
            })}
          </dd>
        </>
      ) : null}
      {sourceTitle ? (
        <>
          <dt>{t("transparency.provenance.document")}</dt>
          <dd>
            {sourceId ? (
              <button className="link-action" type="button" onClick={() => openDocument(sourceId)}>
                <Icon name="pdf" /> {truncateMiddle(sourceTitle, UI_TEXT_LIMITS.modalTitle)}
              </button>
            ) : (
              sourceTitle
            )}
          </dd>
        </>
      ) : null}
    </dl>
  );
}

function toInputNumber(value, language) {
  if (value === null || value === undefined) {
    return "";
  }
  const text = String(value);
  return language === "nl" ? text.replace(".", ",") : text;
}

// Correct (or add) one value of one sample. The backend scores the sample
// again and keeps applying the correction on later reprocessing until it is
// removed; values derived from it are recalculated.
function CorrectionEditor({ sampleId, parameter, unit, value, correction, onDone, onCorrectionChange, language, t }) {
  const [text, setText] = useState(toInputNumber(correction?.value ?? value, language));
  const [note, setNote] = useState(correction?.note || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(action) {
    setBusy(true);
    setError("");
    try {
      await action();
      await onCorrectionChange?.();
      onDone();
    } catch (err) {
      setError(String(err.message || err));
      setBusy(false);
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    const number = Number(text.trim().replace(",", "."));
    if (!text.trim() || !Number.isFinite(number)) {
      setError(t("correction.invalid"));
      return;
    }
    run(() => setCorrection(sampleId, { parameter, value: number, note: note.trim() || null }));
  }

  const original = correction ? correction.original_value : value;
  return (
    <form className="correction-editor" onSubmit={handleSubmit}>
      <p className="muted">
        {original === null || original === undefined
          ? t("correction.noOriginal")
          : t("correction.original", { value: formatValue(original, language), unit: unit || "" })}{" "}
        {t("correction.explain")}
      </p>
      <div className="correction-fields">
        <label>
          <span>{t("correction.value")}</span>
          <span className="correction-input">
            <input
              autoFocus
              disabled={busy}
              inputMode="decimal"
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
            {unit ? <span className="muted">{unit}</span> : null}
          </span>
        </label>
        <label>
          <span>{t("correction.note")}</span>
          <input
            disabled={busy}
            maxLength={200}
            placeholder={t("correction.notePlaceholder")}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </label>
      </div>
      {error ? <p className="error-text compact-error">{error}</p> : null}
      <div className="correction-actions">
        <button className="primary-action inline" disabled={busy} type="submit">
          {busy ? t("correction.saving") : t("correction.save")}
        </button>
        {correction ? (
          <button
            className="secondary-action inline"
            disabled={busy}
            type="button"
            onClick={() => run(() => removeCorrection(sampleId, parameter))}
          >
            {t("correction.remove")}
          </button>
        ) : null}
        <button className="ghost-action" disabled={busy} type="button" onClick={onDone}>
          {t("correction.cancel")}
        </button>
      </div>
    </form>
  );
}

// A value with its unit, a "corrected" badge when a user corrected it, an
// "implausible" badge when it breaks a plausibility rule (the value is left as
// reported), a "*" for the lutum method note (explained under the panel), and
// the button that opens the correction form.
function ValueCell({ value, unit, correction, corrected, warnings = [], disagreement = null, methodNote = "", onEdit, parameter, language, t }) {
  const isCorrected = Boolean(correction) || Boolean(corrected);
  const badgeTitle = correction
    ? [
        correction.original_value === null || correction.original_value === undefined
          ? t("correction.noOriginal")
          : t("correction.original", { value: formatValue(correction.original_value, language), unit: unit || "" }),
        correction.note,
      ]
        .filter(Boolean)
        .join(" · ")
    : t("correction.badgeTitle");
  return (
    <td className="number value-cell">
      {formatValue(value, language)}
      {unit ? <span className="muted"> {unit}</span> : null}
      {methodNote && METHOD_NOTE_PARAMETERS.includes(parameter) ? (
        <sup className="method-star" title={methodNote}>*</sup>
      ) : null}
      {isCorrected ? (
        <span className="correction-badge" title={badgeTitle}>
          {t("correction.badge")}
        </span>
      ) : null}
      {warnings.length ? (
        <span
          className="plausibility-badge"
          title={[...warnings.map((warning) => describePlausibility(warning, t, language)), t("transparency.plausibility.unchanged")].join(" ")}
        >
          <Icon name="warning" />
          {t("transparency.plausibility.badge")}
        </span>
      ) : null}
      {disagreement ? (
        <span
          className="lab-disagreement-tag"
          title={t(`transparency.labDisagreement.${disagreement.resolution}`, {
            parameter: formatParameterName(parameter),
            ...disagreement,
          })}
        >
          {t("transparency.labDisagreement.tag")}
        </span>
      ) : null}
      {onEdit ? (
        <button
          aria-label={t("correction.edit", { parameter: formatParameterName(parameter) })}
          className="correction-edit"
          title={t("correction.edit", { parameter: formatParameterName(parameter) })}
          type="button"
          onClick={onEdit}
        >
          <Icon name="edit" />
        </button>
      ) : null}
    </td>
  );
}

// A table row that can unfold a "how was this calculated" line underneath when
// the API sends provenance for the value, and show a correction form (`extra`).
function ExpandableRow({ cells, row, colSpan, language, t, extra = null }) {
  const [isOpen, setIsOpen] = useState(false);
  const hasProvenance = Boolean(provenanceFor(row));
  const [first, ...rest] = cells;
  return (
    <>
      <tr className={isOpen ? "is-expanded" : ""}>
        <td>
          {hasProvenance ? (
            <button
              aria-expanded={isOpen}
              className="criterion-toggle"
              type="button"
              onClick={() => setIsOpen((open) => !open)}
              title={t("transparency.howCalculated")}
            >
              <Icon name="chevron" />
              {first}
            </button>
          ) : (
            first
          )}
        </td>
        {rest.map((cell, index) => (
          <React.Fragment key={index}>{cell}</React.Fragment>
        ))}
      </tr>
      {isOpen ? (
        <tr className="criterion-provenance-row">
          <td colSpan={colSpan}>
            <Provenance row={row} language={language} t={t} />
          </td>
        </tr>
      ) : null}
      {extra ? (
        <tr className="criterion-correction-row">
          <td colSpan={colSpan}>{extra}</td>
        </tr>
      ) : null}
    </>
  );
}

// The warning for a score resting on less than half its criteria' weight,
// naming the criteria that were not measured.
function IncompleteBanner({ coverage, missing, t }) {
  const percent = coverage?.fraction != null ? Math.round(Number(coverage.fraction) * 100) : null;
  return (
    <div className="incomplete-banner" role="note">
      <Icon name="warning" />
      <div>
        <strong>{t("transparency.incomplete")}</strong>
        <p>
          {t("transparency.incompleteBody", {
            present: coverage?.criteria_present ?? 0,
            total: coverage?.criteria_total ?? 0,
            percent: percent ?? "–",
          })}
        </p>
        {missing.length ? (
          <p>
            {t("transparency.incompleteMissing", {
              list: missing.map((criterion) => formatParameterName(criterion.parameter)).join(", "),
            })}
          </p>
        ) : null}
      </div>
    </div>
  );
}

function CriteriaTable({ criteria, rowsByParameter, warningsByParameter, methodNote, sampleId, onCorrectionChange, language, t }) {
  const [editing, setEditing] = useState("");
  const scored = criteria.filter((criterion) => criterion.result !== "missing");
  const canEdit = Boolean(sampleId && onCorrectionChange);
  if (!scored.length) {
    return <p className="muted">{t("transparency.noScoredCriteria")}</p>;
  }
  return (
    <div className="table-scroll">
      <table className="data-table criteria-table">
        <thead>
          <tr>
            <th>{t("transparency.col.parameter")}</th>
            <th>{t("common.value")}</th>
            <th>{t("transparency.col.norm")}</th>
            <th>{t("transparency.col.weight")}</th>
            <th>{t("transparency.col.result")}</th>
            <th>{t("transparency.col.gap")}</th>
          </tr>
        </thead>
        <tbody>
          {scored.map((criterion) => {
            const row = rowsByParameter.get(criterion.parameter) ?? { value: criterion.value, unit: criterion.unit };
            return (
              <ExpandableRow
                colSpan={6}
                key={criterion.parameter}
                language={language}
                row={row}
                t={t}
                extra={
                  editing === criterion.parameter ? (
                    <CorrectionEditor
                      correction={row.correction}
                      language={language}
                      parameter={criterion.parameter}
                      sampleId={sampleId}
                      t={t}
                      unit={criterion.unit}
                      value={criterion.value}
                      onCorrectionChange={onCorrectionChange}
                      onDone={() => setEditing("")}
                    />
                  ) : null
                }
                cells={[
                  formatParameterName(criterion.parameter),
                  <ValueCell
                    corrected={criterion.corrected}
                    correction={row.correction}
                    language={language}
                    parameter={criterion.parameter}
                    t={t}
                    unit={criterion.unit}
                    value={criterion.value}
                    warnings={warningsByParameter.get(criterion.parameter)}
                    methodNote={methodNote}
                    disagreement={describeLabDisagreement(row, language)}
                    onEdit={canEdit ? () => setEditing(criterion.parameter) : null}
                  />,
                  <td title={criterion.normText || undefined}>
                    {formatNorm(criterion, language)}
                    {criterion.normOverridden ? (
                      <span
                        className="norm-overridden-badge"
                        title={t("norms.defaultWas", {
                          norm: formatNorm({ ...criterion, min: criterion.defaultMin, max: criterion.defaultMax }, language),
                        })}
                      >
                        {t("norms.changedBadge")}
                      </span>
                    ) : null}
                    {criterion.basis && criterion.basis !== "-" ? (
                      <span className="criterion-basis">{t("transparency.basis", { basis: criterion.basis.toUpperCase() })}</span>
                    ) : null}
                  </td>,
                  <td className="number">{formatValue(criterion.weight, language)}</td>,
                  <td>
                    <ResultBadge result={criterion.result} t={t} />
                  </td>,
                  <td>{formatNormGap(criterion, language, t)}</td>,
                ]}
              />
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function MeasuredValuesTable({ rows, warningsByParameter, methodNote, sampleId, onCorrectionChange, language, t }) {
  const [editing, setEditing] = useState("");
  const canEdit = Boolean(sampleId && onCorrectionChange);
  if (!rows.length) {
    return <p className="muted">{t("transparency.noMeasuredValues")}</p>;
  }
  return (
    <div className="table-scroll">
      <table className="data-table criteria-table">
        <thead>
          <tr>
            <th>{t("transparency.col.parameter")}</th>
            <th>{t("common.value")}</th>
            <th>{t("common.unit")}</th>
            <th>{t("common.report")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <ExpandableRow
              colSpan={4}
              key={row.parameter}
              language={language}
              row={row}
              t={t}
              extra={
                editing === row.parameter ? (
                  <CorrectionEditor
                    correction={row.correction}
                    language={language}
                    parameter={row.parameter}
                    sampleId={sampleId}
                    t={t}
                    unit={row.unit}
                    value={row.value}
                    onCorrectionChange={onCorrectionChange}
                    onDone={() => setEditing("")}
                  />
                ) : null
              }
              cells={[
                formatParameterName(row.parameter),
                <ValueCell
                  correction={row.correction}
                  language={language}
                  parameter={row.parameter}
                  t={t}
                  value={row.value}
                  warnings={warningsByParameter.get(row.parameter)}
                  methodNote={methodNote}
                  disagreement={describeLabDisagreement(row, language)}
                  onEdit={canEdit ? () => setEditing(row.parameter) : null}
                />,
                <td>{row.unit || "-"}</td>,
                <td title={row.document_title || row.document_id}>
                  {truncateMiddle(row.document_title || row.document_id || "-", UI_TEXT_LIMITS.table)}
                </td>,
              ]}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function ScoreDetailPanel({
  target,
  targets = [],
  candidates = [],
  initialSampleId = "",
  averageSample = null,
  sortRows = (rows) => rows,
  onTargetChange,
  onClose,
  onCorrectionChange = null,
  language = DEFAULT_LANGUAGE,
  t = createTranslator(DEFAULT_LANGUAGE),
}) {
  const closeRef = useRef(null);
  const [sampleId, setSampleId] = useState(initialSampleId || candidates[0]?.sample_id || "");
  const [addingParameter, setAddingParameter] = useState("");

  useEffect(() => {
    if (initialSampleId) {
      setSampleId(initialSampleId);
    }
  }, [initialSampleId]);

  // Focus moves into the panel on open and back to whatever opened it on close.
  useEffect(() => {
    const opener = document.activeElement;
    closeRef.current?.focus();
    function handleKey(event) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("keydown", handleKey);
      if (opener instanceof HTMLElement) {
        opener.focus();
      }
    };
  }, []);

  const sample = candidates.find((candidate) => candidate.sample_id === sampleId) ?? candidates[0] ?? null;
  const coverage = sample?.coverage?.[target] ?? null;
  const criteria = useMemo(() => getCriteria(sample, target), [sample, target]);
  const groups = splitCriteria(criteria);
  const scoredRows = useMemo(() => sortRows(sample?.scored_parameters || []), [sample, sortRows]);
  const rowsByParameter = useMemo(() => indexScoredRows(scoredRows), [scoredRows]);
  const warningsByParameter = useMemo(() => indexPlausibility(sample ? [sample] : []), [sample]);
  const plausibilityWarnings = getPlausibilityWarnings(sample);
  const methodNoteWarning = getMethodNote(sample);
  const methodNote = methodNoteWarning
    ? t("transparency.methodNote", { value: formatValue(methodNoteWarning.value, language) })
    : "";
  // The footnote explains a "*", so it is only shown when a starred row is.
  const shownParameters = criteria
    ? criteria.filter((criterion) => criterion.result !== "missing").map((criterion) => criterion.parameter)
    : scoredRows.map((row) => row.parameter);
  const showMethodNote = Boolean(methodNote) && shownParameters.some((name) => METHOD_NOTE_PARAMETERS.includes(name));
  const noData = hasNoMeasuredCriteria(coverage);
  const lowCoverage = isLowCoverage(coverage);
  const weightPercent = coverage?.fraction != null ? Math.round(Number(coverage.fraction) * 100) : null;

  const targetOptions = targets.map((name) => ({ value: name, label: name }));
  const sampleOptions = candidates.map((candidate) => ({
    value: candidate.sample_id,
    label: truncateMiddle(candidate.display_name, UI_TEXT_LIMITS.chip),
  }));

  // Rendered into <body>: the dashboard's wrappers form stacking contexts that
  // would otherwise let the page header paint over the drawer.
  return createPortal(
    <div
      className="modal-backdrop score-detail-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <aside aria-labelledby="score-detail-title" aria-modal="true" className="score-detail-drawer" role="dialog">
        <header className="score-detail-header">
          <div>
            <span className="eyebrow">{t("transparency.eyebrow")}</span>
            <h3 id="score-detail-title">{target}</h3>
          </div>
          <button className="ghost-action" ref={closeRef} type="button" onClick={onClose}>
            {t("common.close")}
          </button>
        </header>

        <div className="score-detail-controls">
          {targetOptions.length > 1 ? (
            <FilterSelect
              className="chart-target-select"
              label={t("dashboard.chooseGoal")}
              value={target}
              onChange={onTargetChange}
              options={targetOptions}
            />
          ) : null}
          {sampleOptions.length > 1 ? (
            <FilterSelect
              className="chart-target-select"
              label={t("common.sample")}
              value={sample?.sample_id}
              onChange={setSampleId}
              options={sampleOptions}
            />
          ) : null}
        </div>

        <div className="score-detail-body">
          {averageSample ? (
            <section className="score-detail-section">
              <h4>{t("transparency.averageTitle")}</h4>
              <p className="muted">{t("transparency.averageBody")}</p>
              <div className="table-scroll">
                <table className="data-table criteria-table">
                  <thead>
                    <tr>
                      <th>{t("common.sample")}</th>
                      <th>{t("dashboard.activeScore")}</th>
                      <th>{t("transparency.col.criteria")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {candidates.map((candidate) => (
                      <tr
                        className={candidate.sample_id === sample?.sample_id ? "is-active" : ""}
                        key={candidate.sample_id}
                      >
                        <td>
                          <button className="link-action" type="button" onClick={() => setSampleId(candidate.sample_id)}>
                            {truncateMiddle(candidate.display_name, UI_TEXT_LIMITS.table)}
                          </button>
                        </td>
                        <td className="number">{formatScore(measuredScore(candidate, target), language)}</td>
                        <td>{formatCoverageCount(candidate.coverage?.[target], t) || "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}

          {sample ? (
            <section className="score-detail-summary">
              <div className="score-detail-score">
                <strong>{formatScore(measuredScore(sample, target), language)}</strong>
                <span className="muted">{truncateMiddle(sample.display_name, UI_TEXT_LIMITS.modalTitle)}</span>
              </div>
              {coverage?.criteria_total ? (
                <p className="score-detail-coverage">
                  <b>{formatCoverageCount(coverage, t)}</b>
                  {weightPercent != null ? ` · ${t("transparency.weightShare", { percent: weightPercent })}` : null}
                </p>
              ) : null}
              {lowCoverage && !noData ? (
                <IncompleteBanner coverage={coverage} missing={groups.missing} t={t} />
              ) : null}
              {noData ? (
                <p className="coverage-warning" role="note">
                  <Icon name="warning" />
                  {t("transparency.noDataLong")}
                </p>
              ) : null}
              {plausibilityWarnings.length ? (
                <details className="plausibility-note">
                  <summary>
                    <Icon name="warning" />
                    {t("transparency.plausibility.summary", { count: plausibilityWarnings.length })}
                  </summary>
                  <ul>
                    {plausibilityWarnings.map((warning, index) => (
                      <li key={`${warning.rule}-${warning.parameter}-${index}`}>
                        {describePlausibility(warning, t, language, { short: true })}
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null}
            </section>
          ) : null}

          <details className="score-detail-explain">
            <summary>{t("transparency.howScoreWorks")}</summary>
            <p>{t("transparency.howScoreWorksBody")}</p>
            <p>{t("transparency.missingIsUnknown")}</p>
          </details>

          {criteria ? (
            <>
              <section className="score-detail-section">
                <h4>
                  {t("transparency.criteriaTitle")}
                  <span className="muted">
                    {" "}
                    {t("transparency.criteriaTally", { pass: groups.pass.length, fail: groups.fail.length })}
                  </span>
                </h4>
                <CriteriaTable
                  criteria={criteria}
                  language={language}
                  rowsByParameter={rowsByParameter}
                  sampleId={sample?.sample_id}
                  t={t}
                  warningsByParameter={warningsByParameter}
                  methodNote={methodNote}
                  onCorrectionChange={onCorrectionChange}
                />
              </section>
              {groups.missing.length ? (
                <section className="score-detail-section">
                  <h4>{t("transparency.missingTitle", { count: groups.missing.length })}</h4>
                  <p className="muted">{t("transparency.missingBody")}</p>
                  <ul className="missing-criteria">
                    {groups.missing.map((criterion) => (
                      <li key={criterion.parameter}>
                        {formatParameterName(criterion.parameter)}
                        <span className="muted">
                          {" "}
                          {formatNorm(criterion, language)} · {t("transparency.weightValue", { weight: formatValue(criterion.weight, language) })}
                        </span>
                        {onCorrectionChange && sample && addingParameter !== criterion.parameter ? (
                          <button className="link-action correction-add" type="button"
                                  onClick={() => setAddingParameter(criterion.parameter)}>
                            {t("correction.add")}
                          </button>
                        ) : null}
                        {addingParameter === criterion.parameter ? (
                          <CorrectionEditor
                            language={language}
                            parameter={criterion.parameter}
                            sampleId={sample.sample_id}
                            t={t}
                            unit={criterion.unit}
                            value={null}
                            onCorrectionChange={onCorrectionChange}
                            onDone={() => setAddingParameter("")}
                          />
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}
            </>
          ) : (
            <section className="score-detail-section">
              <h4>{t("transparency.measuredTitle")}</h4>
              <p className="muted">{t("transparency.measuredBody")}</p>
              <MeasuredValuesTable
                language={language}
                rows={scoredRows}
                sampleId={sample?.sample_id}
                t={t}
                warningsByParameter={warningsByParameter}
                methodNote={methodNote}
                onCorrectionChange={onCorrectionChange}
              />
            </section>
          )}
          {showMethodNote ? <p className="method-footnote">* {methodNote}</p> : null}
        </div>
      </aside>
    </div>,
    document.body,
  );
}
