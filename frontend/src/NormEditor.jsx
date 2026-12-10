import React, { useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { downloadNormTemplateBlob } from "./api";
import { FilterSelect } from "./components";
import { translateApiError } from "./i18n";
import { saveBlob } from "./saveBlob";
import { formatNorm } from "./transparency";

// The user's own norms: changed limits for criteria, saved per account
// (/api/norms) and applied by the backend to every analysis until reset. The
// backend checks every change again (services/norms.py).

const key = (target, parameter) => `${target}\u0000${parameter}`;
const TEMPLATE_FILE_NAME = "CBC-eigen-normen.xlsx";

export function overridesForApi(overrides) {
  return (overrides || [])
    .filter((item) => !item.stale)
    .map(({ target, parameter, min, max }) => ({ target, parameter, min, max }));
}

// /api/norms rows in the page's shape. defaultMin/defaultMax are the stored
// norm now; savedDefault* the stored norm when the change was saved.
export function fromSavedNorms(rows) {
  return (rows || []).map((row) => ({
    target: row.target,
    parameter: row.parameter,
    unit: row.unit || "",
    min: row.min ?? null,
    max: row.max ?? null,
    defaultMin: row.default_min ?? null,
    defaultMax: row.default_max ?? null,
    savedDefaultMin: row.saved_default_min ?? null,
    savedDefaultMax: row.saved_default_max ?? null,
    defaultChanged: Boolean(row.default_changed),
    stale: Boolean(row.stale),
  }));
}

// The criteria of one target with their stored (default) limits, taken from
// the first analysed sample that has them; in average mode from the members.
function targetCriteria(samples, target) {
  const pool = (samples || []).flatMap((sample) => [sample, ...(sample.members || [])]);
  const list = pool.map((sample) => sample?.criteria?.[target]).find((items) => Array.isArray(items) && items.length);
  return (list || []).map((raw) => ({
    parameter: raw.parameter,
    unit: raw.unit || "",
    basis: raw.basis || "",
    defaultMin: raw.norm_overridden ? raw.default_min ?? null : raw.min ?? null,
    defaultMax: raw.norm_overridden ? raw.default_max ?? null : raw.max ?? null,
  }));
}

// Plain digits for an input: formatValue's thousands separator ("1.500" in
// Dutch) would read back as 1.5.
function limitText(value, language) {
  if (value == null) {
    return "";
  }
  const text = String(value);
  return language === "nl" ? text.replace(".", ",") : text;
}

// "" is no limit; otherwise a number of 0 or more, with comma or point.
function parseLimit(text) {
  const clean = String(text ?? "").trim().replace(",", ".");
  if (!clean) {
    return { value: null };
  }
  const number = Number(clean);
  return Number.isFinite(number) && number >= 0 ? { value: number } : { error: true };
}

export default function NormEditor({
  samples,
  targets,
  initialTarget,
  overrides,
  language,
  t,
  onApply,
  onUploadTemplate,
  onClose,
}) {
  const [target, setTarget] = useState(initialTarget || targets[0] || "");
  const [draft, setDraft] = useState(() =>
    Object.fromEntries(
      (overrides || []).filter((item) => !item.stale).map((item) => [
        key(item.target, item.parameter),
        { ...item, minText: limitText(item.min, language), maxText: limitText(item.max, language) },
      ]),
    ),
  );
  const [isApplying, setIsApplying] = useState(false);
  const [error, setError] = useState("");
  const fileInputRef = useRef(null);

  const criteria = useMemo(() => targetCriteria(samples, target), [samples, target]);
  const targetOptions = useMemo(() => targets.map((name) => ({ value: name, label: name })), [targets]);

  function entryFor(criterion) {
    return (
      draft[key(target, criterion.parameter)] || {
        target,
        parameter: criterion.parameter,
        unit: criterion.unit,
        defaultMin: criterion.defaultMin,
        defaultMax: criterion.defaultMax,
        minText: limitText(criterion.defaultMin, language),
        maxText: limitText(criterion.defaultMax, language),
      }
    );
  }

  function updateEntry(criterion, field, text) {
    const entry = entryFor(criterion);
    setDraft((current) => ({ ...current, [key(target, criterion.parameter)]: { ...entry, [field]: text } }));
  }

  function resetEntry(criterion) {
    setDraft((current) => {
      const next = { ...current };
      delete next[key(target, criterion.parameter)];
      return next;
    });
  }

  // The draft as overrides: only rows whose limits differ from the default,
  // or a message naming the first row that cannot be used.
  function collect() {
    const result = [];
    for (const entry of Object.values(draft)) {
      const min = parseLimit(entry.minText);
      const max = parseLimit(entry.maxText);
      const label = `${entry.target}: ${entry.parameter}`;
      if (min.error || max.error) {
        return { problem: t("norms.error.number", { label }) };
      }
      if (min.value == null && max.value == null) {
        return { problem: t("norms.error.noLimit", { label }) };
      }
      if (min.value != null && max.value != null && min.value > max.value) {
        return { problem: t("norms.error.minAboveMax", { label }) };
      }
      if (min.value !== entry.defaultMin || max.value !== entry.defaultMax) {
        result.push({
          target: entry.target,
          parameter: entry.parameter,
          unit: entry.unit,
          min: min.value,
          max: max.value,
          defaultMin: entry.defaultMin,
          defaultMax: entry.defaultMax,
        });
      }
    }
    return { overrides: result };
  }

  async function apply(next) {
    setError("");
    setIsApplying(true);
    try {
      await onApply(next);
      onClose();
    } catch (err) {
      setError(err.message);
    } finally {
      setIsApplying(false);
    }
  }

  async function handleDownload() {
    setError("");
    try {
      saveBlob(await downloadNormTemplateBlob(), TEMPLATE_FILE_NAME);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    }
  }

  async function handleUpload(event) {
    const file = event.target.files?.[0];
    // Cleared so that choosing the same file again fires onChange again.
    event.target.value = "";
    if (!file) {
      return;
    }
    setError("");
    setIsApplying(true);
    try {
      await onUploadTemplate(file);
      onClose();
    } catch (err) {
      setError(err.message);
    } finally {
      setIsApplying(false);
    }
  }

  function handleApply(event) {
    event.preventDefault();
    const { problem, overrides: next } = collect();
    if (problem) {
      setError(problem);
      return;
    }
    apply(next);
  }

  return createPortal(
    <div className="modal-backdrop" role="presentation">
      <form className="modal-card modal-wide norm-editor" role="dialog" aria-modal="true" onSubmit={handleApply}>
        <div className="modal-header">
          <div>
            <h2>{t("norms.title")}</h2>
            <p className="muted">{t("norms.body")}</p>
          </div>
          <button className="ghost-action" type="button" onClick={onClose} disabled={isApplying}>
            {t("common.close")}
          </button>
        </div>
        <div className="norm-editor-toolbar">
          <FilterSelect
            className="chart-target-select"
            label={t("dashboard.chooseGoal")}
            value={target}
            onChange={setTarget}
            options={targetOptions}
            disabled={isApplying}
          />
          {onUploadTemplate ? (
            <div className="norm-editor-excel">
              <button className="secondary-action inline" type="button" onClick={handleDownload} disabled={isApplying}>
                {t("norms.downloadTemplate")}
              </button>
              <input
                ref={fileInputRef}
                accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                className="hidden-file-input"
                type="file"
                onChange={handleUpload}
              />
              <button
                className="secondary-action inline"
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={isApplying}
              >
                {t("norms.uploadTemplate")}
              </button>
            </div>
          ) : null}
        </div>
        <div className="table-scroll norm-editor-table-shell">
          {criteria.length ? (
            <table className="data-table norm-editor-table">
              <thead>
                <tr>
                  <th>{t("manual.parameter")}</th>
                  <th>{t("norms.default")}</th>
                  <th>{t("norms.min")}</th>
                  <th>{t("norms.max")}</th>
                  <th aria-label={t("norms.resetRow")} />
                </tr>
              </thead>
              <tbody>
                {criteria.map((criterion) => {
                  const entry = entryFor(criterion);
                  const isChanged = Boolean(draft[key(target, criterion.parameter)]);
                  return (
                    <tr key={criterion.parameter} className={isChanged ? "is-changed" : ""}>
                      <td>
                        {criterion.parameter}
                        {criterion.basis && criterion.basis !== "-" ? (
                          <span className="criterion-basis">{t("transparency.basis", { basis: criterion.basis.toUpperCase() })}</span>
                        ) : null}
                      </td>
                      <td className="muted">{formatNorm({ min: criterion.defaultMin, max: criterion.defaultMax, unit: criterion.unit }, language)}</td>
                      <td>
                        <input
                          className="norm-editor-input"
                          inputMode="decimal"
                          value={entry.minText}
                          placeholder={t("norms.noLimit")}
                          onChange={(event) => updateEntry(criterion, "minText", event.target.value)}
                          aria-label={`${t("norms.min")} ${criterion.parameter}`}
                          disabled={isApplying}
                        />
                      </td>
                      <td>
                        <input
                          className="norm-editor-input"
                          inputMode="decimal"
                          value={entry.maxText}
                          placeholder={t("norms.noLimit")}
                          onChange={(event) => updateEntry(criterion, "maxText", event.target.value)}
                          aria-label={`${t("norms.max")} ${criterion.parameter}`}
                          disabled={isApplying}
                        />
                      </td>
                      <td>
                        {isChanged ? (
                          <button
                            className="ghost-action inline"
                            type="button"
                            onClick={() => resetEntry(criterion)}
                            disabled={isApplying}
                          >
                            {t("norms.resetRow")}
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : (
            <p className="muted">{t("norms.noCriteria")}</p>
          )}
        </div>
        {error && <p className="error-text">{error}</p>}
        <div className="modal-actions">
          <button
            className="secondary-action"
            type="button"
            onClick={() => apply([])}
            disabled={isApplying || !(overrides || []).length}
          >
            {t("norms.resetAll")}
          </button>
          <button className="primary-action loading-action" type="submit" disabled={isApplying}>
            {isApplying && <span className="button-spinner" aria-hidden="true" />}
            {t("norms.save")}
          </button>
        </div>
      </form>
    </div>,
    document.body,
  );
}

// One line per override, for the banner and the report.
export function describeOverride(item, language, t) {
  if (item.stale) {
    return t("norms.staleLine", { target: item.target, parameter: item.parameter });
  }
  const line = t("norms.overrideLine", {
    target: item.target,
    parameter: item.parameter,
    used: formatNorm({ min: item.min, max: item.max, unit: item.unit }, language),
    default: formatNorm({ min: item.defaultMin, max: item.defaultMax, unit: item.unit }, language),
  });
  if (!item.defaultChanged) {
    return line;
  }
  return `${line} ${t("norms.defaultChangedNote", {
    was: formatNorm({ min: item.savedDefaultMin, max: item.savedDefaultMax, unit: item.unit }, language),
  })}`;
}
