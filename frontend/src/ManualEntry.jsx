import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./components";
import { LOOSE_PROJECT, ProjectPicker, resolveProject } from "./ProjectPicker";
import {
  createManualEntry,
  downloadTemplateBlob,
  getJob,
  listProjects,
  listTemplateFields,
  uploadTemplate,
} from "./api";
import { translateApiError, translateJobMessage } from "./i18n";
import { saveBlob } from "./saveBlob";

// Values entered without a lab-report PDF: the Excel template (download, fill
// in, upload) or the entry form. Both become a document the backend processes
// like a PDF (pipeline/manual_input.py), so the user then lands on the analysis.

const MAX_FORM_SAMPLES = 12;
const JOB_POLL_MS = 800;
// Same rule as pipeline/manual_input.py: a number, optionally after < > ≤ ≥.
const VALUE_PATTERN = /^\s*([<>≤≥]=?)?\s*(\d+([.,]\d+)?|[.,]\d+)\s*$/;
const TEMPLATE_FILE_NAME = "CBO-monsterwaarden-template.xlsx";

let nextSampleId = 1;
function newSample() {
  nextSampleId += 1;
  return { id: `s${nextSampleId}`, name: "", values: {} };
}

export function ManualInputPanel({ language, t, onGoAnalyse }) {
  const [mode, setMode] = useState(null);
  const [isDownloading, setIsDownloading] = useState(false);
  const [error, setError] = useState("");

  async function handleDownload() {
    setError("");
    setIsDownloading(true);
    try {
      saveBlob(await downloadTemplateBlob(), TEMPLATE_FILE_NAME);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsDownloading(false);
    }
  }

  return (
    <aside className="panel manual-input-panel">
      <div className="manual-input-copy">
        <span className="eyebrow">{t("manual.eyebrow")}</span>
        <h2>{t("manual.title")}</h2>
        <p className="muted">{t("manual.body")}</p>
      </div>
      <div className="manual-input-actions">
        <button className="secondary-action inline" type="button" onClick={() => setMode("form")}>
          <Icon name="edit" />
          {t("manual.enterByHand")}
        </button>
        <button className="secondary-action inline" type="button" onClick={handleDownload} disabled={isDownloading}>
          <Icon name="files" />
          {isDownloading ? t("common.loading") : t("manual.downloadTemplate")}
        </button>
        <button className="secondary-action inline" type="button" onClick={() => setMode("template")}>
          <Icon name="upload" />
          {t("manual.uploadTemplate")}
        </button>
      </div>
      {error && <p className="error-text">{error}</p>}
      {/* Portalled: inside the panel the next panel on the page drew over it. */}
      {mode &&
        createPortal(
          <ManualEntryModal
            mode={mode}
            language={language}
            t={t}
            onClose={() => setMode(null)}
            onGoAnalyse={onGoAnalyse}
          />,
          document.body,
        )}
    </aside>
  );
}

function ManualEntryModal({ mode, language, t, onClose, onGoAnalyse }) {
  const [title, setTitle] = useState("");
  const [projects, setProjects] = useState([]);
  const [projectId, setProjectId] = useState(LOOSE_PROJECT);
  // The project actually sent: a loose one is made once, so resubmitting
  // after a name clash reuses it.
  const resolvedProjectRef = useRef({ choice: "", id: "" });
  const [file, setFile] = useState(null);
  const [fields, setFields] = useState([]);
  const [samples, setSamples] = useState(() => [newSample()]);
  const [phase, setPhase] = useState("edit");
  const [error, setError] = useState("");
  const [createdDocument, setCreatedDocument] = useState(null);
  // Names already used in the chosen project: [{name, suggestion}], and the
  // user's choice per name ("new" or "combine").
  const [clashes, setClashes] = useState([]);
  const [nameChoices, setNameChoices] = useState({});
  const fileInputRef = useRef(null);
  const isForm = mode === "form";
  const isBusy = phase === "saving" || phase === "processing";

  useEffect(() => {
    let cancelled = false;
    const loads = [listProjects(), isForm ? listTemplateFields() : Promise.resolve([])];
    Promise.all(loads)
      .then(([projectData, fieldData]) => {
        if (!cancelled) {
          setProjects(projectData || []);
          setFields(fieldData || []);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(translateApiError(err.message, language, t));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isForm, language, t]);

  const groups = useMemo(() => {
    const result = [];
    for (const field of fields) {
      const last = result[result.length - 1];
      if (last && last.name === field.group) {
        last.fields.push(field);
      } else {
        result.push({ name: field.group, advanced: Boolean(field.advanced), fields: [field] });
      }
    }
    return result;
  }, [fields]);

  function updateSample(sampleId, change) {
    setSamples((current) => current.map((sample) => (sample.id === sampleId ? change(sample) : sample)));
  }

  function formProblem() {
    const names = samples.map((sample) => sample.name.trim());
    if (names.some((name) => !name)) {
      return t("manual.error.sampleName");
    }
    const repeated = names.find((name, index) => names.indexOf(name) !== index);
    if (repeated) {
      return t("manual.error.duplicateName", { name: repeated });
    }
    for (const sample of samples) {
      for (const [key, value] of Object.entries(sample.values)) {
        if (String(value).trim() && !VALUE_PATTERN.test(value)) {
          const label = fields.find((field) => field.key === key)?.label || key;
          return t("manual.error.badValue", { value, sample: sample.name.trim(), parameter: label });
        }
      }
    }
    const hasValue = samples.some((sample) => Object.values(sample.values).some((value) => String(value).trim()));
    return hasValue ? "" : t("manual.error.noValues");
  }

  async function waitForJob(job) {
    let current = job;
    while (current && !["completed", "failed"].includes(current.status)) {
      await new Promise((resolve) => window.setTimeout(resolve, JOB_POLL_MS));
      current = await getJob(current.id);
    }
    return current;
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (phase === "clash") {
      submit(nameChoices);
      return;
    }
    if (!title.trim()) {
      setError(t("upload.error.titleRequired"));
      return;
    }
    const problem = isForm ? formProblem() : !file ? t("manual.error.noFile") : "";
    if (problem) {
      setError(problem);
      return;
    }
    submit(null);
  }

  async function chosenProjectId() {
    if (resolvedProjectRef.current.choice !== projectId) {
      resolvedProjectRef.current = { choice: projectId, id: (await resolveProject(projectId, projects)).id };
    }
    return resolvedProjectRef.current.id;
  }

  async function submit(choices) {
    setError("");
    setPhase("saving");
    try {
      const sendProjectId = await chosenProjectId();
      const created = isForm
        ? await createManualEntry({
            title: title.trim(),
            project_id: sendProjectId,
            samples: samples.map((sample) => ({
              name: sample.name.trim(),
              values: Object.fromEntries(
                Object.entries(sample.values).filter(([, value]) => String(value).trim()),
              ),
            })),
            name_choices: choices || {},
          })
        : await uploadTemplate({ file, title, projectId: sendProjectId, nameChoices: choices });
      if (created.nameClashes) {
        setClashes(created.nameClashes);
        setNameChoices(Object.fromEntries(created.nameClashes.map((clash) => [clash.name, choices?.[clash.name] || "new"])));
        setPhase("clash");
        return;
      }
      setCreatedDocument(created);
      if (created.duplicate_of) {
        setPhase("duplicate");
        return;
      }
      setPhase("processing");
      const job = await waitForJob(created.latest_job);
      if (job?.status === "failed") {
        setError(translateJobMessage(job.error || job.message || "", language, t) || t("manual.failed"));
        setPhase("edit");
        return;
      }
      setPhase("done");
    } catch (err) {
      setError(translateApiError(err.message, language, t));
      setPhase("edit");
    }
  }

  const isFinished = phase === "done" || phase === "duplicate";
  const renamed = Object.entries(createdDocument?.renamed_samples || {});

  return (
    <div className="modal-backdrop" role="presentation">
      <form
        className={`modal-card manual-entry-modal ${isForm ? "modal-wide" : ""}`}
        role="dialog"
        aria-modal="true"
        onSubmit={handleSubmit}
      >
        <div className="modal-header">
          <div>
            <h2>{t(isForm ? "manual.modalTitleForm" : "manual.modalTitleTemplate")}</h2>
            <p className="muted">{t(isForm ? "manual.modalBodyForm" : "manual.modalBodyTemplate")}</p>
          </div>
          <button className="ghost-action" type="button" onClick={onClose} disabled={isBusy}>
            {t("common.close")}
          </button>
        </div>

        {isFinished ? (
          <div className="manual-entry-result">
            <p className="success-text">{t(phase === "done" ? "manual.done" : "manual.duplicate")}</p>
            {renamed.length ? (
              <ul className="manual-entry-renamed">
                {renamed.map(([from, to]) => (
                  <li key={from}>{t("manual.renamed", { from, to })}</li>
                ))}
              </ul>
            ) : null}
            <div className="modal-actions">
              <button className="ghost-action" type="button" onClick={onClose}>
                {t("common.close")}
              </button>
              <button className="primary-action" type="button" onClick={() => onGoAnalyse(createdDocument.duplicate_of || createdDocument.id)}>
                {t("upload.viewAnalysis")}
              </button>
            </div>
          </div>
        ) : phase === "clash" ? (
          <div className="manual-entry-clash">
            <p>{t("manual.clashIntro")}</p>
            {clashes.map((clash) => (
              <fieldset key={clash.name} className="manual-entry-clash-item">
                <legend>{t("manual.clashName", { name: clash.name })}</legend>
                <label>
                  <input
                    type="radio"
                    name={`clash-${clash.name}`}
                    checked={nameChoices[clash.name] === "new"}
                    onChange={() => setNameChoices((current) => ({ ...current, [clash.name]: "new" }))}
                  />
                  {t("manual.clashNew", { suggestion: clash.suggestion })}
                </label>
                <label>
                  <input
                    type="radio"
                    name={`clash-${clash.name}`}
                    checked={nameChoices[clash.name] === "combine"}
                    onChange={() => setNameChoices((current) => ({ ...current, [clash.name]: "combine" }))}
                  />
                  {t("manual.clashCombine", { name: clash.name })}
                </label>
              </fieldset>
            ))}
            {error && <p className="error-text manual-entry-error">{error}</p>}
            <div className="modal-actions">
              <button className="secondary-action" type="button" onClick={() => setPhase("edit")}>
                {t("manual.clashBack")}
              </button>
              <button className="primary-action" type="submit">
                {t("manual.clashContinue")}
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="manual-entry-setup">
              <label className="field-label">
                {t("manual.titleLabel")}
                <input
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  placeholder={t("manual.titlePlaceholder")}
                  maxLength={180}
                  disabled={isBusy}
                />
              </label>
              <ProjectPicker
                projects={projects}
                value={projectId}
                onChange={setProjectId}
                onProjectCreated={(project) =>
                  setProjects((current) => [project, ...current.filter((item) => item.id !== project.id)])
                }
                disabled={isBusy}
                language={language}
                t={t}
              />
            </div>

            {isForm ? (
              <ManualEntryTable
                groups={groups}
                samples={samples}
                disabled={isBusy}
                t={t}
                onName={(sampleId, name) => updateSample(sampleId, (sample) => ({ ...sample, name }))}
                onValue={(sampleId, key, value) =>
                  updateSample(sampleId, (sample) => ({ ...sample, values: { ...sample.values, [key]: value } }))
                }
                onAdd={() => setSamples((current) => [...current, newSample()])}
                onRemove={(sampleId) => setSamples((current) => current.filter((sample) => sample.id !== sampleId))}
              />
            ) : (
              <div className="manual-entry-file">
                <input
                  ref={fileInputRef}
                  accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                  className="hidden-file-input"
                  type="file"
                  onChange={(event) => setFile(event.target.files?.[0] || null)}
                />
                <button
                  className="secondary-action inline"
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isBusy}
                >
                  <Icon name="upload" />
                  {t("manual.chooseFile")}
                </button>
                <span className={file ? "" : "muted"}>{file ? file.name : t("manual.noFile")}</span>
              </div>
            )}

            {error && <p className="error-text manual-entry-error">{error}</p>}
            <div className="modal-actions">
              <button className="primary-action loading-action" type="submit" disabled={isBusy}>
                {isBusy && <span className="button-spinner" aria-hidden="true" />}
                {isBusy ? t("manual.processing") : t("manual.submit")}
              </button>
            </div>
          </>
        )}
      </form>
    </div>
  );
}

function ManualEntryTable({ groups, samples, disabled, t, onName, onValue, onAdd, onRemove }) {
  // The lab-report notations (cumulative series) are long; they stay folded
  // away unless asked for or already filled in.
  const [showAdvanced, setShowAdvanced] = useState(false);
  const advancedFilled = groups.some(
    (group) =>
      group.advanced &&
      group.fields.some((field) => samples.some((sample) => String(sample.values[field.key] || "").trim())),
  );
  const visibleGroups = groups.filter((group) => !group.advanced || showAdvanced || advancedFilled);
  const hasAdvanced = groups.some((group) => group.advanced);
  return (
    <div className="manual-entry-table-shell">
      <p className="field-hint">
        {t("manual.valueHint")}{" "}
        {hasAdvanced && !advancedFilled ? (
          <button className="link-button" type="button" onClick={() => setShowAdvanced((current) => !current)}>
            {t(showAdvanced ? "manual.hideNotations" : "manual.showNotations")}
          </button>
        ) : null}
      </p>
      <div className="table-scroll">
        <table className="data-table manual-entry-table">
          <thead>
            <tr>
              <th>{t("manual.parameter")}</th>
              <th>{t("manual.unit")}</th>
              {samples.map((sample, index) => (
                <th key={sample.id}>
                  <span className="manual-entry-sample-head">
                    <input
                      value={sample.name}
                      onChange={(event) => onName(sample.id, event.target.value)}
                      placeholder={t("manual.samplePlaceholder", { number: index + 1 })}
                      aria-label={t("manual.sampleName")}
                      maxLength={120}
                      disabled={disabled}
                    />
                    {samples.length > 1 && (
                      <button
                        className="ghost-action icon-action"
                        type="button"
                        onClick={() => onRemove(sample.id)}
                        aria-label={t("manual.removeSample")}
                        title={t("manual.removeSample")}
                        disabled={disabled}
                      >
                        <Icon name="trash" />
                      </button>
                    )}
                  </span>
                </th>
              ))}
              <th>
                <button
                  className="secondary-action inline"
                  type="button"
                  onClick={onAdd}
                  disabled={disabled || samples.length >= MAX_FORM_SAMPLES}
                >
                  {t("manual.addSample")}
                </button>
              </th>
            </tr>
          </thead>
          {visibleGroups.map((group) => (
            <tbody key={group.name}>
              <tr className="manual-entry-group">
                <th colSpan={samples.length + 3}>{group.name}</th>
              </tr>
              {group.fields.map((field) => (
                <tr key={field.key}>
                  <td>{field.label}</td>
                  <td className="muted">{field.unit}</td>
                  {samples.map((sample) => (
                    <td key={sample.id}>
                      <input
                        className="manual-entry-value"
                        inputMode="decimal"
                        value={sample.values[field.key] || ""}
                        onChange={(event) => onValue(sample.id, field.key, event.target.value)}
                        aria-label={`${field.label} ${sample.name}`}
                        disabled={disabled}
                      />
                    </td>
                  ))}
                  <td />
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
    </div>
  );
}
