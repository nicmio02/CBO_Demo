import React, { useEffect, useMemo, useRef, useState } from "react";
import { Icon, PageHelp } from "./components";
import { getStepsForPage } from "./guideContent";
import { ManualInputPanel } from "./ManualEntry";
import { PairingPanel } from "./PairingPanel";
import { LOOSE_PROJECT, ProjectPicker, resolveProject } from "./ProjectPicker";
import {
  IS_DEMO_MODE,
  getProjectPairing,
  listDocuments,
  listJobs,
  listProjects,
  processDocument,
  uploadDocument,
} from "./api";
import { translateApiError, translateJobMessage } from "./i18n";
import { formatFileSize, formatStatus, isPdfFile, truncateMiddle } from "./utils";
import { getSimulatedPdfCatalog } from "./demo/demoApi";

// One page, top to bottom: choose the project, add the PDFs, press one button.
// Each file is uploaded and then queued for processing on the server while the
// next one uploads; the server works through the queue (services/job_queue.py),
// so the batch carries on if this page is closed. The list shows each file's
// state, and the end shows what was paired in the project.

const JOB_POLL_MS = 2000;
const FINISHED_STATES = ["completed", "failed", "duplicate"];
const TITLE_MAX = 180;

let itemCounter = 0;

function newItem(file) {
  itemCounter += 1;
  return {
    key: `${itemCounter}:${file.name}:${file.size}`,
    file,
    title: file.name.replace(/\.pdf$/i, "").trim(),
    // selected -> uploading -> queued -> running -> completed | failed;
    // duplicate when the same PDF was uploaded before.
    state: "selected",
    progress: 0,
    documentId: "",
    job: null,
    error: "",
  };
}

// A job reads queued, running, completed or failed (database.create_job, the worker).
function jobState(job) {
  return job ? job.status : "queued";
}

function UploadPage({ language, onGoAnalyse, onGoFiles, t }) {
  const fileInputRef = useRef(null);
  const [projects, setProjects] = useState([]);
  const [projectChoice, setProjectChoice] = useState(LOOSE_PROJECT);
  const [items, setItems] = useState([]);
  const [batchProject, setBatchProject] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [error, setError] = useState("");
  const [pairing, setPairing] = useState(null);
  const [isPairingOpen, setIsPairingOpen] = useState(false);
  const [latestDocuments, setLatestDocuments] = useState([]);

  const isStarted = Boolean(batchProject);
  const isBusy = items.some((item) => ["uploading", "queued", "running"].includes(item.state));
  const isUploading = items.some((item) => item.state === "uploading");
  const isDone = isStarted && items.length > 0 && items.every((item) => FINISHED_STATES.includes(item.state));
  const doneCount = items.filter((item) => FINISHED_STATES.includes(item.state)).length;

  useEffect(() => {
    listProjects()
      .then((data) => setProjects(data || []))
      .catch((err) => setError(translateApiError(err.message, language, t)));
    refreshLatest();
  }, []);

  function refreshLatest() {
    listDocuments()
      .then((documents) => setLatestDocuments((documents || []).slice(0, 5)))
      .catch(() => setLatestDocuments([]));
  }


  function addSimulatedReport(entry) {
    const syntheticFile = {
      name: entry.filename,
      size: entry.sampleCount * 4200,
      type: "application/pdf",
      demoCatalogId: entry.id,
    };
    setError("");
    setItems((current) => [...current, newItem(syntheticFile)]);
  }

  function updateItem(key, change) {
    setItems((current) => current.map((item) => (item.key === key ? { ...item, ...change } : item)));
  }

  // Poll the jobs of the batch that are still waiting or running.
  const openJobIds = useMemo(
    () => items.filter((item) => item.job && ["queued", "running"].includes(item.state)).map((item) => item.job.id),
    [items],
  );
  useEffect(() => {
    if (!openJobIds.length) return undefined;
    const timer = window.setInterval(async () => {
      try {
        const jobs = await listJobs(openJobIds);
        const byId = Object.fromEntries((jobs || []).map((job) => [job.id, job]));
        setItems((current) =>
          current.map((item) => {
            const job = item.job && byId[item.job.id];
            return job ? { ...item, job, state: jobState(job), error: job.status === "failed" ? job.error || "" : "" } : item;
          }),
        );
      } catch (err) {
        setError(translateApiError(err.message, language, t));
      }
    }, JOB_POLL_MS);
    return () => window.clearInterval(timer);
  }, [openJobIds.join(","), language, t]);

  // Once every file is finished, show what the project's pairing came to.
  useEffect(() => {
    if (!isDone || !batchProject) return;
    refreshLatest();
    getProjectPairing(batchProject.id)
      .then(setPairing)
      .catch((err) => setError(translateApiError(err.message, language, t)));
  }, [isDone, batchProject?.id]);

  function addFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const pdfs = files.filter(isPdfFile);
    setError(!pdfs.length ? t("upload.error.pdfOnly") : pdfs.length < files.length ? t("upload.error.someSkipped") : "");
    setItems((current) => [...current, ...pdfs.map(newItem)]);
  }

  async function startBatch(event) {
    event.preventDefault();
    const selected = items.filter((item) => item.state === "selected");
    if (!selected.length) {
      setError(t("upload.error.choosePdf"));
      return;
    }
    if (selected.some((item) => !item.title.trim())) {
      setError(t("upload.error.titleRequired"));
      return;
    }
    setError("");
    let project;
    try {
      project = await resolveProject(projectChoice, projects);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
      return;
    }
    setBatchProject(project);
    for (const item of selected) {
      await uploadAndQueue(item, project.id);
    }
  }

  async function uploadAndQueue(item, projectId) {
    updateItem(item.key, { state: "uploading", progress: 0, error: "" });
    let document;
    try {
      document = await uploadDocument({
        file: item.file,
        title: item.title.trim(),
        onProgress: (fraction) => updateItem(item.key, { progress: fraction }),
      });
    } catch (err) {
      updateItem(item.key, { state: "failed", error: translateApiError(err.message, language, t) });
      return;
    }
    if (document.duplicate_of) {
      // A stored copy that was never processed (processing did not start, e.g. the
      // page closed or the request failed) is processed now, in this batch's project.
      if (!document.latest_job && document.status === "uploaded") {
        await queue(item.key, document.duplicate_of, projectId);
        return;
      }
      // Already uploaded and processed (same file): left where it is, not moved or redone.
      updateItem(item.key, { state: "duplicate", documentId: document.duplicate_of, existingTitle: document.title });
      return;
    }
    await queue(item.key, document.id, projectId);
  }

  async function queue(key, documentId, projectId) {
    updateItem(key, { documentId, state: "queued", error: "" });
    try {
      const job = await processDocument(documentId, { project_id: projectId });
      updateItem(key, { job, state: jobState(job) });
    } catch (err) {
      updateItem(key, { state: "failed", error: translateApiError(err.message, language, t) });
    }
  }

  // The same PDF again: read it again, keeping corrections and names. With a
  // project chosen for this upload it moves there (that is why it was uploaded
  // again); with "No project" it stays where it is.
  async function reprocessDuplicate(item) {
    updateItem(item.key, { state: "queued", error: "" });
    const intoProject = projectChoice !== LOOSE_PROJECT && batchProject?.id;
    try {
      const job = await processDocument(item.documentId, intoProject ? { project_id: batchProject.id } : null);
      updateItem(item.key, { job, state: jobState(job) });
    } catch (err) {
      updateItem(item.key, { state: "failed", error: translateApiError(err.message, language, t) });
    }
  }

  function retry(item) {
    setPairing(null);
    if (item.documentId) {
      queue(item.key, item.documentId, batchProject.id);
    } else {
      uploadAndQueue(item, batchProject.id);
    }
  }

  function reset() {
    setItems([]);
    setBatchProject(null);
    setPairing(null);
    setError("");
    setProjectChoice(LOOSE_PROJECT);
  }

  function statusText(item) {
    if (item.state === "uploading") {
      return t("batch.state.uploading", { percent: Math.round(item.progress * 100) });
    }
    if (item.state === "running" && item.job?.message) {
      return translateJobMessage(item.job.message, language, t);
    }
    if (item.state === "completed" && item.job?.message) {
      return translateJobMessage(item.job.message, language, t);
    }
    if (item.state === "duplicate") {
      return t("batch.state.duplicate", { title: item.existingTitle || "" });
    }
    return t(`batch.state.${item.state}`);
  }

  function barWidth(item) {
    if (item.state === "uploading") return item.progress * 100;
    if (item.state === "running") return item.job?.progress || 5;
    if (item.state === "completed") return 100;
    return 0;
  }

  const failedCount = items.filter((item) => item.state === "failed").length;
  const duplicateCount = items.filter((item) => item.state === "duplicate").length;
  const completedCount = items.filter((item) => item.state === "completed").length;

  return (
    <section className="page-grid upload-studio is-intake upload-batch-page">
      <div className="upload-studio-header">
        <div>
          <h1>{t("upload.headerTitle")}</h1>
          <p>{t("upload.headerBody")}</p>
        </div>
        <PageHelp language={language} steps={getStepsForPage("upload")} t={t} />
      </div>

      <form className="panel upload-batch-form" onSubmit={startBatch}>
        <div className="upload-batch-project">
          <ProjectPicker
            projects={projects}
            value={projectChoice}
            onChange={setProjectChoice}
            onProjectCreated={(project) =>
              setProjects((current) => [project, ...current.filter((item) => item.id !== project.id)])
            }
            disabled={isStarted}
            language={language}
            t={t}
          />
        </div>

        {!isStarted && IS_DEMO_MODE && (
          <div className="demo-upload-box">
            <div className="demo-upload-notice">
              <strong>{t("demo.uploadNoticeTitle")}</strong>
              <p>{t("demo.uploadNoticeBody")}</p>
            </div>
            <div className="demo-sim-grid">
              {getSimulatedPdfCatalog().map((entry) => (
                <div key={entry.id} className="demo-sim-card">
                  <div>
                    <span className="eyebrow">{entry.lab}</span>
                    <h3>{entry.title}</h3>
                    <p>{t(entry.descriptionKey)}</p>
                  </div>
                  <button
                    type="button"
                    className="secondary-action inline"
                    onClick={() => addSimulatedReport(entry)}
                  >
                    <Icon name="upload" />
                    {t("demo.loadSample")}
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {!isStarted && !IS_DEMO_MODE && (
          <div
            className={`upload-drop-zone ${isDragging ? "is-dragging" : ""} ${items.length ? "has-file" : ""}`}
            onDragEnter={(event) => {
              event.preventDefault();
              setIsDragging(true);
            }}
            onDragOver={(event) => event.preventDefault()}
            onDragLeave={() => setIsDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setIsDragging(false);
              addFiles(event.dataTransfer.files);
            }}
          >
            <button className="upload-drop-button" type="button" onClick={() => fileInputRef.current?.click()}>
              <span className="upload-button-icon">
                <Icon name="upload" />
              </span>
              <span>{items.length ? t("upload.chooseMore") : t("upload.button")}</span>
            </button>
            <div className="drop-copy">
              <strong>{isDragging ? t("upload.dropActive") : items.length ? t("upload.dropAdd") : t("upload.dropIdle")}</strong>
            </div>
            <input
              ref={fileInputRef}
              accept="application/pdf"
              className="hidden-file-input"
              multiple
              type="file"
              onChange={(event) => {
                addFiles(event.target.files);
                event.target.value = "";
              }}
            />
          </div>
        )}

        {items.length > 0 && (
          <ul className="upload-batch-list" aria-label={t("upload.queueLabel")}>
            {items.map((item) => (
              <li className={`upload-batch-row is-${item.state}`} key={item.key}>
                <div className="upload-batch-file">
                  {item.state === "selected" ? (
                    <input
                      value={item.title}
                      onChange={(event) => updateItem(item.key, { title: event.target.value })}
                      maxLength={TITLE_MAX}
                      aria-label={t("upload.titleLabel")}
                      placeholder={t("upload.titlePlaceholder")}
                    />
                  ) : (
                    <strong title={item.title}>{truncateMiddle(item.title, 60)}</strong>
                  )}
                  <small title={item.file.name}>
                    {truncateMiddle(item.file.name, 60)} · {formatFileSize(item.file, language, t)}
                  </small>
                </div>
                <div className="upload-batch-status">
                  {item.state !== "selected" && (
                    <>
                      <span className={`upload-batch-state state-${item.state}`}>{statusText(item)}</span>
                      {["uploading", "running", "completed"].includes(item.state) && (
                        <span className="upload-batch-bar" aria-hidden="true">
                          <span style={{ width: `${barWidth(item)}%` }} />
                        </span>
                      )}
                      {item.state === "failed" && item.error && <small className="error-text">{item.error}</small>}
                    </>
                  )}
                </div>
                <div className="upload-batch-action">
                  {item.state === "selected" && (
                    <button
                      className="ghost-action icon-action"
                      type="button"
                      onClick={() => setItems((current) => current.filter((other) => other.key !== item.key))}
                      aria-label={t("upload.removeFile")}
                      title={t("upload.removeFile")}
                    >
                      <Icon name="trash" />
                    </button>
                  )}
                  {item.state === "failed" && (
                    <button className="secondary-action inline compact-action" type="button" onClick={() => retry(item)}>
                      {t("batch.retry")}
                    </button>
                  )}
                  {item.state === "duplicate" && (
                    <button
                      className="secondary-action inline compact-action"
                      type="button"
                      onClick={() => reprocessDuplicate(item)}
                      title={t("files.reprocessHint")}
                    >
                      {t("files.reprocess")}
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}

        {!isStarted && (
          <button className="primary-action upload-submit" type="submit" disabled={!items.length}>
            {t("batch.start")}
          </button>
        )}
        {isStarted && !isDone && (
          <p className="muted upload-batch-progress">
            {t("batch.progress", { done: doneCount, total: items.length })}{" "}
            {!isUploading && isBusy ? t("batch.keepsRunning") : ""}
          </p>
        )}
        {error && <p className="error-text">{error}</p>}

        {isDone && (
          <div className="upload-batch-summary">
            <h2>{t("batch.summaryTitle")}</h2>
            <ul>
              <li>{t("batch.summaryCompleted", { count: completedCount })}</li>
              {duplicateCount > 0 && <li>{t("batch.summaryDuplicates", { count: duplicateCount })}</li>}
              {failedCount > 0 && <li className="error-text">{t("batch.summaryFailed", { count: failedCount })}</li>}
              {pairing?.pairings.length > 0 && <li>{t("batch.summaryPaired", { count: pairing.pairings.length })}</li>}
              {pairing?.conflicts.length > 0 && (
                <li className="pairing-hint">
                  <Icon name="warning" />
                  {t("batch.summaryConflicts", { count: pairing.conflicts.length })}
                </li>
              )}
            </ul>
            <div className="upload-batch-summary-actions">
              {pairing?.conflicts.length > 0 && (
                <button className="secondary-action inline pairing-attention" type="button" onClick={() => setIsPairingOpen(true)}>
                  <Icon name="warning" />
                  {t("pairing.openConflicts")}
                </button>
              )}
              <button className="primary-action inline" type="button" onClick={() => onGoAnalyse("")}>
                {t("batch.openAnalysis")}
              </button>
              <button className="ghost-action inline" type="button" onClick={reset}>
                {t("batch.newUpload")}
              </button>
            </div>
          </div>
        )}
      </form>

      <ManualInputPanel language={language} t={t} onGoAnalyse={onGoAnalyse} />

      <aside className="panel latest-upload-panel">
        <div className="latest-upload-heading">
          <div>
            <span className="eyebrow">{t("upload.latestEyebrow")}</span>
            <h2>{t("upload.latestTitle")}</h2>
          </div>
          <button className="secondary-action inline" type="button" onClick={onGoFiles}>
            {t("upload.viewAllFiles")}
          </button>
        </div>
        {latestDocuments.length > 0 ? (
          <div className="latest-upload-list">
            {latestDocuments.map((document) => (
              <div className="latest-upload-item" key={document.id}>
                <strong title={document.title || document.original_name}>
                  {document.title || document.original_name || t("common.document")}
                </strong>
                <small title={document.original_name}>
                  {document.original_name || "-"}
                  {document.latest_job && ` · ${formatStatus(document.latest_job.status, t)}`}
                </small>
              </div>
            ))}
          </div>
        ) : (
          <p className="muted">{t("upload.latestEmpty")}</p>
        )}
      </aside>

      {isPairingOpen && batchProject && (
        <PairingPanel
          projectId={batchProject.id}
          projectName={batchProject.name}
          language={language}
          t={t}
          onClose={() => {
            setIsPairingOpen(false);
            getProjectPairing(batchProject.id)
              .then(setPairing)
              .catch((err) => setError(translateApiError(err.message, language, t)));
          }}
          onChanged={() => {}}
        />
      )}
    </section>
  );
}

export default UploadPage;
