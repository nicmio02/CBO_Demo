import React, { useEffect, useMemo, useRef, useState } from "react";
import { Icon, FilterSelect, PageHelp } from "./components";
import { getStepsForPage } from "./guideContent";
import { selectableProjects } from "./ProjectPicker";

const DOCUMENT_CACHE_TTL_MS = 2 * 60 * 1000;
const PROJECT_CREATE_OPTION = "__create_project__";
import {
  createProject,
  deleteDocument,
  getDocumentFileBlob,
  listDocuments,
  listProjects,
  processDocument,
  updateDocument,
  updateDocumentsProject,
} from "./api";
import { isNoValuesMessage, translateApiError, translateJobMessage } from "./i18n";
import {
  documentPreviewCache,
  formatByteSize,
  formatDateTime,
  formatDocumentCount,
  formatOwnerLabel,
  formatSampleCount,
  formatStatus,
  getDocumentCacheKey,
  isAdminSession,
  rememberPreviewUrl,
  truncateEnd,
  truncateMiddle,
  UI_TEXT_LIMITS,
} from "./utils";

const NO_PROJECT_GROUP_ID = "__no_project__";
// How often the list is refreshed while a report is being processed.
const PROCESSING_POLL_MS = 4000;

function isBeingProcessed(document) {
  return ["queued", "processing"].includes(document.status)
    || ["queued", "running"].includes(document.latest_job?.status);
}

// Reads a report again, after an error or a parser fix. Corrections and
// renames are kept and the project is paired again (backend/app/services/pipeline.py).
function ReprocessButton({ document, disabled, onReprocess, t }) {
  const busy = isBeingProcessed(document);
  return (
    <button
      className="secondary-action inline"
      disabled={disabled || busy}
      type="button"
      onClick={() => onReprocess(document)}
      title={t("files.reprocessHint")}
    >
      <Icon name="refresh" />
      {busy ? t("status.processing") : t("files.reprocess")}
    </button>
  );
}

// A failed document used to show only the red status chip: the backend already
// returns why it failed, but nothing rendered it, so the one case where the user
// most needs a next step was the one case that explained nothing. A processed
// document that gave no values says why as well.
function DocumentFailureReason({ document, language, t }) {
  const job = document.latest_job;
  const gaveNoValues = document.status === "processed" && isNoValuesMessage(job?.message);
  if (document.status !== "failed" && !gaveNoValues) {
    return null;
  }
  const reason = translateJobMessage(job?.error || job?.message || "", language, t);
  return (
    <small className="file-card-failure">
      {reason || t("files.failureUnknown")}
    </small>
  );
}

// A document of hand-entered values (source_type "template") is an Excel
// workbook, which a browser cannot preview.
function TemplateCardPreview({ t }) {
  return (
    <div className="file-preview" aria-label={t("files.previewLabel")}>
      <div className="file-preview-placeholder is-template">
        <Icon name="grid" />
        <span>{t("files.templatePreview")}</span>
      </div>
      <span className="file-preview-badge">
        <Icon name="grid" />
        {t("files.templateBadge")}
      </span>
    </div>
  );
}

function DocumentCardPreview({ document, t }) {
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewError, setPreviewError] = useState(false);

  useEffect(() => {
    let isActive = true;

    setPreviewUrl("");
    setPreviewError(false);
    const cachedUrl = documentPreviewCache.get(document.id);
    if (cachedUrl) {
      rememberPreviewUrl(document.id, cachedUrl);
      setPreviewUrl(cachedUrl);
      return () => {
        isActive = false;
      };
    }

    getDocumentFileBlob(document.id)
      .then((blob) => {
        if (!isActive) {
          return;
        }
        const objectUrl = URL.createObjectURL(blob);
        rememberPreviewUrl(document.id, objectUrl);
        setPreviewUrl(objectUrl);
      })
      .catch(() => {
        if (isActive) {
          setPreviewError(true);
        }
      });

    return () => {
      isActive = false;
    };
  }, [document.id]);

  return (
    <div className="file-preview" aria-label={t("files.previewLabel")}>
      {previewUrl ? (
        <iframe
          src={`${previewUrl}#page=1&toolbar=0&navpanes=0&scrollbar=0&view=FitH`}
          title={`${t("files.previewLabel")}: ${document.title}`}
        />
      ) : (
        <div className="file-preview-placeholder">
          <Icon name={previewError ? "pdf" : "refresh"} />
          <span>{previewError ? t("files.previewUnavailable") : t("files.previewLoading")}</span>
        </div>
      )}
      <span className="file-preview-badge">
        <Icon name="pdf" />
        PDF
      </span>
    </div>
  );
}

function FilesPage({
  documentCache,
  language,
  t,
  user,
  onDocumentRemoved,
  onDocumentsLoaded,
}) {
  const cacheKey = getDocumentCacheKey(user);
  const cacheMatches = documentCache?.cacheKey === cacheKey;
  const [documents, setDocuments] = useState(() =>
    cacheMatches ? documentCache.documents : [],
  );
  const [error, setError] = useState("");
  const [viewer, setViewer] = useState(null);
  const [viewerError, setViewerError] = useState("");
  const [loadingDocumentId, setLoadingDocumentId] = useState("");
  const [deletingDocumentId, setDeletingDocumentId] = useState("");
  const [reprocessingId, setReprocessingId] = useState("");
  const [fileSearch, setFileSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [ownerFilter, setOwnerFilter] = useState("all");
  const [sortMode, setSortMode] = useState("newest");
  const [viewMode, setViewMode] = useState("grid");
  const [isLoading, setIsLoading] = useState(() =>
    cacheMatches ? documentCache.isLoading && !documentCache.documents.length : true,
  );
  const [selected, setSelected] = useState([]);
  const [projects, setProjects] = useState([]);
  const [bulkProjectId, setBulkProjectId] = useState("");
  const [isProjectCreatorOpen, setIsProjectCreatorOpen] = useState(false);
  const [newProjectName, setNewProjectName] = useState("");
  const [isCreatingProject, setIsCreatingProject] = useState(false);
  const [isMovingDocuments, setIsMovingDocuments] = useState(false);
  const [projectAssignError, setProjectAssignError] = useState("");
  const [expandedProjectFolders, setExpandedProjectFolders] = useState({});
  const newProjectNameInputRef = useRef(null);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) {
      return undefined;
    }

    const phoneQuery = window.matchMedia("(max-width: 760px)");
    const applyPhoneDefault = (matches) => {
      if (matches) {
        setViewMode("rows");
      }
    };
    applyPhoneDefault(phoneQuery.matches);

    const handleChange = (event) => applyPhoneDefault(event.matches);
    phoneQuery.addEventListener?.("change", handleChange);
    return () => phoneQuery.removeEventListener?.("change", handleChange);
  }, []);

  const visibleOwnerCount = useMemo(
    () => new Set(documents.map((document) => document.user_id)).size,
    [documents],
  );
  const adminMode = isAdminSession(user) || visibleOwnerCount > 1;

  const ownerOptions = useMemo(
    () =>
      Array.from(
        documents.reduce((map, document) => {
          if (document.user_id) {
            map.set(document.user_id, {
              id: document.user_id,
              label: formatOwnerLabel(document),
            });
          }
          return map;
        }, new Map()).values(),
      ).sort((a, b) => a.label.localeCompare(b.label)),
    [documents],
  );

  const statusOptions = useMemo(
    () =>
      Array.from(new Set(documents.map((document) => document.status).filter(Boolean))).sort(),
    [documents],
  );

  const bulkProjectOptions = useMemo(
    () => [
      { value: "", label: t("analysis.noProject") },
      ...selectableProjects(projects).map((project) => ({
        value: project.id,
        label: project.name,
      })),
      {
        value: PROJECT_CREATE_OPTION,
        label: t("analysis.newProject"),
        className: "filter-select-create-option",
        onSelect: () => setIsProjectCreatorOpen(true),
      },
    ],
    [projects, t],
  );

  useEffect(() => {
    let cancelled = false;
    listProjects()
      .then((projectData) => {
        if (!cancelled) {
          setProjects(projectData || []);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setProjects([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!isProjectCreatorOpen) {
      return undefined;
    }
    const timer = window.setTimeout(() => newProjectNameInputRef.current?.focus(), 20);
    return () => window.clearTimeout(timer);
  }, [isProjectCreatorOpen]);

  function toggleDocumentSelected(documentId) {
    setSelected((current) =>
      current.includes(documentId)
        ? current.filter((id) => id !== documentId)
        : [...current, documentId],
    );
  }

  function clearSelection() {
    setSelected([]);
    setBulkProjectId("");
    setIsProjectCreatorOpen(false);
    setNewProjectName("");
    setProjectAssignError("");
  }

  function handleBulkProjectSelect(nextProjectId) {
    setBulkProjectId(nextProjectId);
    setIsProjectCreatorOpen(false);
  }

  async function handleCreateBulkProject(event) {
    event?.preventDefault();
    const name = newProjectName.trim();
    if (!name || isCreatingProject) {
      return;
    }
    setProjectAssignError("");
    setIsCreatingProject(true);
    try {
      const project = await createProject({ name, document_id: selected[0] });
      setProjects((current) => {
        const withoutDuplicate = current.filter((item) => item.id !== project.id);
        return [project, ...withoutDuplicate];
      });
      setBulkProjectId(project.id);
      setNewProjectName("");
      setIsProjectCreatorOpen(false);
    } catch (err) {
      setProjectAssignError(translateApiError(err.message, language, t));
    } finally {
      setIsCreatingProject(false);
    }
  }

  async function assignSelectedDocumentsToProject() {
    if (!selected.length || isMovingDocuments) {
      return;
    }
    setProjectAssignError("");
    setIsMovingDocuments(true);
    try {
      const data = await updateDocumentsProject({
        document_ids: selected,
        project_id: bulkProjectId || null,
      });
      setDocuments(data || []);
      clearSelection();
    } catch (err) {
      setProjectAssignError(translateApiError(err.message, language, t));
    } finally {
      setIsMovingDocuments(false);
    }
  }

  const filteredDocuments = useMemo(() => {
    const query = fileSearch.trim().toLowerCase();
    return [...documents]
      .filter((document) => statusFilter === "all" || document.status === statusFilter)
      .filter((document) => !adminMode || ownerFilter === "all" || document.user_id === ownerFilter)
      .filter((document) => {
        if (!query) {
          return true;
        }
        return [
          document.title,
          document.original_name,
          document.user_id,
          document.owner_username,
          document.owner_company_name,
          document.project_name,
          document.status,
          document.latest_job?.status,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(query);
      })
      .sort((a, b) => {
        if (sortMode === "oldest") {
          return new Date(a.created_at) - new Date(b.created_at);
        }
        if (sortMode === "title") {
          return a.title.localeCompare(b.title);
        }
        if (sortMode === "owner") {
          return formatOwnerLabel(a).localeCompare(formatOwnerLabel(b));
        }
        return new Date(b.created_at) - new Date(a.created_at);
      });
  }, [adminMode, documents, fileSearch, ownerFilter, sortMode, statusFilter]);

  const documentProjectGroups = useMemo(() => {
    const groupsById = new Map();
    const noProjectGroup = {
      id: NO_PROJECT_GROUP_ID,
      name: t("files.noProjectFolder"),
      documents: [],
      isFallback: true,
    };

    // Uploads done "without a project" each have a loose project; on screen
    // they are one folder with the documents that have no project at all.
    const looseProjectIds = new Set(projects.filter((project) => project.is_loose).map((project) => project.id));

    filteredDocuments.forEach((document) => {
      if (!document.project_id || looseProjectIds.has(document.project_id)) {
        noProjectGroup.documents.push(document);
        return;
      }
      if (!groupsById.has(document.project_id)) {
        groupsById.set(document.project_id, {
          id: document.project_id,
          name: document.project_name || t("files.untitledProjectFolder"),
          documents: [],
          isFallback: false,
        });
      }
      groupsById.get(document.project_id).documents.push(document);
    });

    const groups = [...groupsById.values()].sort((a, b) => {
      if (b.documents.length !== a.documents.length) {
        return b.documents.length - a.documents.length;
      }
      return a.name.localeCompare(b.name);
    });

    if (noProjectGroup.documents.length) {
      groups.push(noProjectGroup);
    }

    return groups;
  }, [filteredDocuments, projects, t]);

  function toggleProjectFolder(groupId) {
    setExpandedProjectFolders((current) => ({
      ...current,
      [groupId]: !current[groupId],
    }));
  }

  function loadDocuments({ background = false } = {}) {
    if (!background) {
      setIsLoading(true);
    }
    setError("");
    listDocuments()
      .then((items) => {
        setDocuments(items);
        onDocumentsLoaded?.(items);
      })
      .catch((err) => setError(translateApiError(err.message, language, t)))
      .finally(() => setIsLoading(false));
  }

  useEffect(() => {
    if (cacheMatches) {
      setDocuments(documentCache.documents);
      setIsLoading(documentCache.isLoading && !documentCache.documents.length);
      if (documentCache.error) {
        setError(translateApiError(documentCache.error, language, t));
      }
    }
  }, [cacheMatches, documentCache?.documents, documentCache?.error, documentCache?.isLoading, language, t]);

  useEffect(() => {
    if (cacheMatches && documentCache.isLoading) {
      return;
    }
    const cacheIsFresh =
      cacheMatches &&
      documentCache.loadedAt &&
      Date.now() - documentCache.loadedAt < DOCUMENT_CACHE_TTL_MS;
    if (cacheIsFresh) {
      setIsLoading(false);
      return;
    }
    loadDocuments({ background: cacheMatches && documentCache.documents.length > 0 });
  }, [cacheKey]);

  const anyBeingProcessed = documents.some(isBeingProcessed);
  useEffect(() => {
    if (!anyBeingProcessed) {
      return undefined;
    }
    const timer = window.setTimeout(() => loadDocuments({ background: true }), PROCESSING_POLL_MS);
    return () => window.clearTimeout(timer);
  }, [anyBeingProcessed, documents]);

  async function handleReprocess(document) {
    if (!window.confirm(t("files.reprocessConfirm", { title: document.title || document.original_name }))) {
      return;
    }
    setError("");
    setReprocessingId(document.id);
    try {
      const job = await processDocument(document.id);
      setDocuments((current) =>
        current.map((item) => (item.id === document.id ? { ...item, status: "processing", latest_job: job } : item)),
      );
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setReprocessingId("");
    }
  }

  useEffect(() => {
    return () => {
      if (viewer?.url) {
        URL.revokeObjectURL(viewer.url);
      }
    };
  }, [viewer]);

  useEffect(() => {
    setSelected((current) => {
      const documentIds = new Set(documents.map((document) => document.id));
      const next = current.filter((id) => documentIds.has(id));
      return next.length === current.length ? current : next;
    });
  }, [documents]);

  async function loadPdf(document, mode = "view") {
    setViewerError("");
    setLoadingDocumentId(document.id);
    const newWindow = mode === "open" ? window.open("", "_blank") : null;
    if (newWindow) {
      newWindow.opener = null;
    }
    try {
      const blob = await getDocumentFileBlob(document.id);
      const url = URL.createObjectURL(blob);
      if (mode === "download") {
        const link = window.document.createElement("a");
        link.href = url;
        link.download = document.original_name || `${document.title}.xlsx`;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      } else if (mode === "open") {
        if (newWindow) {
          newWindow.location.href = url;
        } else {
          window.open(url, "_blank", "noopener,noreferrer");
        }
      } else {
        setViewer({ document, url });
      }
    } catch (err) {
      if (newWindow) {
        newWindow.close();
      }
      setViewerError(translateApiError(err.message, language, t));
    } finally {
      setLoadingDocumentId("");
    }
  }

  function closeViewer() {
    setViewer(null);
  }

  async function handleDeleteDocument(document) {
    const confirmed = window.confirm(t("files.deleteConfirm", { title: document.title }));
    if (!confirmed) {
      return;
    }

    setViewerError("");
    setDeletingDocumentId(document.id);
    try {
      await deleteDocument(document.id);
      setDocuments((current) => current.filter((item) => item.id !== document.id));
      onDocumentRemoved?.(document.id);
      if (viewer?.document?.id === document.id) {
        closeViewer();
      }
    } catch (err) {
      setViewerError(translateApiError(err.message, language, t));
    } finally {
      setDeletingDocumentId("");
    }
  }

  return (
    <section className="page-grid files-grid">
      <div className="upload-studio-header page-header">
        <div>
          <h1>{t("files.title")}</h1>
          <p>{t("files.body")}</p>
        </div>
        <div className="page-header-meta">
          <span>{t("files.archiveCount", { count: documents.length })}</span>
          {adminMode && <span>{t("files.adminScope")}</span>}
          <PageHelp language={language} steps={getStepsForPage("files")} t={t} />
        </div>
      </div>

      <div className="panel file-list file-archive-panel">
        <div className="file-panel-heading">
          <div>
            <span className="eyebrow">{t("files.archive")}</span>
            <h2>{t("files.storedPdfs")}</h2>
          </div>
          <div className="file-panel-actions">
            <span>{t("files.visibleCount", { count: filteredDocuments.length })}</span>
            <div className="file-view-toggle" role="group" aria-label={t("files.viewMode")}>
              <button
                className={viewMode === "grid" ? "active" : ""}
                type="button"
                onClick={() => setViewMode("grid")}
                title={t("files.gridView")}
              >
                <Icon name="grid" />
                <span>{t("files.gridView")}</span>
              </button>
              <button
                className={viewMode === "rows" ? "active" : ""}
                type="button"
                onClick={() => setViewMode("rows")}
                title={t("files.rowView")}
              >
                <Icon name="rows" />
                <span>{t("files.rowView")}</span>
              </button>
            </div>
            <button className="secondary-action inline" type="button" onClick={loadDocuments}>
              <Icon name="refresh" />
              {isLoading ? t("files.loading") : t("files.refresh")}
            </button>
          </div>
        </div>
        <div className="file-filter-bar">
          <label className="file-search-field">
            <Icon name="search" />
            <input
              value={fileSearch}
              onChange={(event) => setFileSearch(event.target.value)}
              placeholder={t("files.searchPlaceholder")}
            />
          </label>
          <FilterSelect
            label={t("files.filterStatus")}
            value={statusFilter}
            onChange={setStatusFilter}
            options={[
              { value: "all", label: t("files.allStatuses") },
              ...statusOptions.map((status) => ({
                value: status,
                label: formatStatus(status, t),
              })),
            ]}
          />
          {adminMode && (
            <FilterSelect
              label={t("files.filterOwner")}
              value={ownerFilter}
              onChange={setOwnerFilter}
              options={[
                { value: "all", label: t("files.allOwners") },
                ...ownerOptions.map((owner) => ({
                  value: owner.id,
                  label: owner.label,
                })),
              ]}
            />
          )}
          <FilterSelect
            label={t("files.sort")}
            value={sortMode}
            onChange={setSortMode}
            options={[
              { value: "newest", label: t("files.sortNewest") },
              { value: "oldest", label: t("files.sortOldest") },
              { value: "title", label: t("files.sortTitle") },
              ...(adminMode ? [{ value: "owner", label: t("files.sortOwner") }] : []),
            ]}
          />
        </div>
        {selected.length > 0 && (
          <div className="file-bulk-action-bar">
            <span>{t("files.selectedCount", { count: selected.length })}</span>
            <FilterSelect
              className="file-bulk-project-select"
              label={t("analysis.project")}
              value={bulkProjectId}
              onChange={handleBulkProjectSelect}
              options={bulkProjectOptions}
              disabled={isMovingDocuments}
            />
            {isProjectCreatorOpen && (
              <form className="project-create-popover" onSubmit={handleCreateBulkProject}>
                <input
                  ref={newProjectNameInputRef}
                  value={newProjectName}
                  onChange={(event) => setNewProjectName(event.target.value)}
                  placeholder={t("analysis.newProjectPlaceholder")}
                  disabled={isCreatingProject}
                />
                <div className="project-create-popover-actions">
                  <button
                    className="secondary-action inline"
                    type="button"
                    onClick={() => {
                      setIsProjectCreatorOpen(false);
                      setNewProjectName("");
                    }}
                    disabled={isCreatingProject}
                  >
                    {t("common.close")}
                  </button>
                  <button
                    className="primary-action inline"
                    type="submit"
                    disabled={!newProjectName.trim() || isCreatingProject}
                  >
                    {isCreatingProject ? t("admin.saving") : t("analysis.createProject")}
                  </button>
                </div>
              </form>
            )}
            <button
              className="primary-action inline"
              type="button"
              onClick={assignSelectedDocumentsToProject}
              disabled={isMovingDocuments}
            >
              {isMovingDocuments ? t("files.assigningProject") : t("files.assignProject")}
            </button>
            <button
              className="ghost-action inline"
              type="button"
              onClick={clearSelection}
              disabled={isMovingDocuments}
            >
              {t("files.clearSelection")}
            </button>
          </div>
        )}
        {projectAssignError && <p className="error-text">{projectAssignError}</p>}
        {error && <p className="error-text">{error}</p>}
        {viewerError && <p className="error-text">{viewerError}</p>}
        <div className="sample-project-folders file-project-folders">
          {documentProjectGroups.map((group) => {
            const isExpanded = Boolean(expandedProjectFolders[group.id]);
            const selectedInGroup = group.documents.filter((document) =>
              selected.includes(document.id),
            ).length;
            return (
              <section
                className={isExpanded ? "sample-project-folder is-expanded" : "sample-project-folder"}
                key={group.id}
              >
                <button
                  className={
                    isExpanded ? "sample-project-folder-button expanded" : "sample-project-folder-button"
                  }
                  type="button"
                  onClick={() => toggleProjectFolder(group.id)}
                >
                  <span className="sample-project-title">
                    <span className="sample-project-icon" aria-hidden="true">
                      <Icon name="files" />
                    </span>
                    <span>
                      <strong>{group.name}</strong>
                      <small>{formatDocumentCount(group.documents.length, language)}</small>
                    </span>
                  </span>
                  <span className="sample-project-meta">
                    {selectedInGroup > 0 && (
                      <span>
                        {formatDocumentCount(selectedInGroup, language)} {t("common.selected").toLowerCase()}
                      </span>
                    )}
                    <span className="sample-project-chevron" aria-hidden="true">&gt;</span>
                  </span>
                </button>
                {isExpanded && (
                  viewMode === "grid" ? (
                    <div className="file-card-grid">
                      {group.documents.map((document) => {
                        const isBusy = loadingDocumentId === document.id;
                        const isDeleting = deletingDocumentId === document.id;
                        return (
                          <article className="file-card" key={document.id}>
                            <label className="file-card-select" aria-label={t("files.selectDocument")}>
                              <input
                                type="checkbox"
                                checked={selected.includes(document.id)}
                                onChange={() => toggleDocumentSelected(document.id)}
                              />
                            </label>
                            <button
                              aria-label={t("files.delete")}
                              className="card-delete-button file-card-delete"
                              disabled={isBusy || isDeleting}
                              type="button"
                              onClick={() => handleDeleteDocument(document)}
                              title={t("files.delete")}
                            >
                              {isDeleting ? (
                                <span className="button-spinner dark" aria-hidden="true" />
                              ) : (
                                <span className="card-delete-x" aria-hidden="true" />
                              )}
                            </button>
                            {document.source_type === "template" ? (
                              <TemplateCardPreview t={t} />
                            ) : (
                              <DocumentCardPreview document={document} t={t} />
                            )}
                            <div className="file-card-body">
                              <span className={`status-pill status-${document.status}`}>
                                {formatStatus(document.status, t)}
                              </span>
                              <div className="file-card-copy">
                                <strong title={document.title}>
                                  {truncateEnd(document.title, UI_TEXT_LIMITS.cardTitle)}
                                </strong>
                                <small>
                                  {formatByteSize(document.file_size, language, t)} - {formatDateTime(document.created_at, language)}
                                </small>
                                {adminMode && <small>{t("files.owner")}: {formatOwnerLabel(document)}</small>}
                                <DocumentFailureReason document={document} language={language} t={t} />
                              </div>
                              <div className="file-actions">
                                {document.source_type === "template" ? (
                                  <button
                                    className="primary-action inline"
                                    disabled={isBusy || isDeleting}
                                    type="button"
                                    onClick={() => loadPdf(document, "download")}
                                  >
                                    <Icon name="grid" />
                                    {isBusy ? t("common.loading") : t("files.downloadExcel")}
                                  </button>
                                ) : (
                                  <>
                                    <button
                                      className="primary-action inline"
                                      disabled={isBusy || isDeleting}
                                      type="button"
                                      onClick={() => loadPdf(document, "view")}
                                    >
                                      <Icon name="eye" />
                                      {isBusy ? t("common.loading") : t("files.viewPdf")}
                                    </button>
                                    <button
                                      className="secondary-action inline"
                                      disabled={isBusy || isDeleting}
                                      type="button"
                                      onClick={() => loadPdf(document, "open")}
                                    >
                                      <Icon name="external" />
                                      {t("files.openPdf")}
                                    </button>
                                  </>
                                )}
                                <ReprocessButton
                                  disabled={isBusy || isDeleting || reprocessingId === document.id}
                                  document={document}
                                  onReprocess={handleReprocess}
                                  t={t}
                                />
                              </div>
                            </div>
                          </article>
                        );
                      })}
                      {!group.documents.length && (
                        <p className="muted sample-project-empty">{t("files.emptyProjectFolder")}</p>
                      )}
                    </div>
                  ) : (
                    <div className="file-row-list">
                      {group.documents.map((document) => {
                        const isBusy = loadingDocumentId === document.id;
                        const isDeleting = deletingDocumentId === document.id;
                        return (
                          <article className="file-row" key={document.id}>
                            <label className="file-row-select" aria-label={t("files.selectDocument")}>
                              <input
                                type="checkbox"
                                checked={selected.includes(document.id)}
                                onChange={() => toggleDocumentSelected(document.id)}
                              />
                            </label>
                            <div className="file-row-main">
                              <span className={`status-pill status-${document.status}`}>
                                {formatStatus(document.status, t)}
                              </span>
                              <div className="file-card-copy">
                                <strong title={document.title}>
                                  {truncateEnd(document.title, UI_TEXT_LIMITS.modalTitle)}
                                </strong>
                                <small>
                                  {formatByteSize(document.file_size, language, t)} - {formatDateTime(document.created_at, language)}
                                </small>
                                <DocumentFailureReason document={document} language={language} t={t} />
                              </div>
                            </div>
                            <div className="file-row-meta">
                              {adminMode && <span>{t("files.owner")}: {formatOwnerLabel(document)}</span>}
                            </div>
                            <div className="file-row-actions">
                              {document.source_type === "template" ? (
                                <button
                                  className="primary-action inline"
                                  disabled={isBusy || isDeleting}
                                  type="button"
                                  onClick={() => loadPdf(document, "download")}
                                >
                                  <Icon name="grid" />
                                  {isBusy ? t("common.loading") : t("files.downloadExcel")}
                                </button>
                              ) : (
                                <>
                                  <button
                                    className="primary-action inline"
                                    disabled={isBusy || isDeleting}
                                    type="button"
                                    onClick={() => loadPdf(document, "view")}
                                  >
                                    <Icon name="eye" />
                                    {isBusy ? t("common.loading") : t("files.viewPdf")}
                                  </button>
                                  <button
                                    className="secondary-action inline"
                                    disabled={isBusy || isDeleting}
                                    type="button"
                                    onClick={() => loadPdf(document, "open")}
                                  >
                                    <Icon name="external" />
                                    {t("files.openPdf")}
                                  </button>
                                </>
                              )}
                              <ReprocessButton
                                disabled={isBusy || isDeleting || reprocessingId === document.id}
                                document={document}
                                onReprocess={handleReprocess}
                                t={t}
                              />
                              <button
                                aria-label={t("files.delete")}
                                className="secondary-action inline file-row-delete"
                                disabled={isBusy || isDeleting}
                                type="button"
                                onClick={() => handleDeleteDocument(document)}
                                title={t("files.delete")}
                              >
                                {isDeleting ? (
                                  <span className="button-spinner dark" aria-hidden="true" />
                                ) : (
                                  <span className="card-delete-x" aria-hidden="true" />
                                )}
                              </button>
                            </div>
                          </article>
                        );
                      })}
                      {!group.documents.length && (
                        <p className="muted sample-project-empty">{t("files.emptyProjectFolder")}</p>
                      )}
                    </div>
                  )
                )}
              </section>
            );
          })}
        </div>
        {!documents.length && !isLoading && <p className="muted">{t("files.empty")}</p>}
        {documents.length > 0 && !filteredDocuments.length && !isLoading && (
          <p className="muted">{t("files.noMatches")}</p>
        )}
        {isLoading && <p className="muted">{t("files.loading")}</p>}
      </div>

      {viewer && (
        <div className="modal-backdrop admin-company-backdrop" role="presentation">
          <div className="modal-card pdf-viewer-modal" role="dialog" aria-modal="true">
            <div className="modal-header">
              <div>
                <span className="eyebrow">{t("files.viewerTitle")}</span>
                <h2 title={viewer.document.title}>
                  {truncateEnd(viewer.document.title, UI_TEXT_LIMITS.modalTitle)}
                </h2>
              </div>
              <button className="ghost-action" type="button" onClick={closeViewer}>
                {t("common.close")}
              </button>
            </div>
            <div className="pdf-frame-shell">
              <iframe src={viewer.url} title={viewer.document.title} />
            </div>
            <div className="modal-actions inline-actions">
              <button
                className="secondary-action inline"
                type="button"
                onClick={() => window.open(viewer.url, "_blank", "noopener,noreferrer")}
              >
                <Icon name="external" />
                {t("files.openPdf")}
              </button>
              <button className="primary-action inline" type="button" onClick={closeViewer}>
                {t("common.close")}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}


export default FilesPage;
