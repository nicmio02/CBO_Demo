import React, { useEffect, useMemo, useState } from "react";
import { Icon, FilterSelect } from "./components";
import AdminAIChecks from "./AdminAIChecks";

const cbcLogoUrl = assetUrl("assets/cbc_logo.png");
import {
  approvePendingAccount,
  changeAccountStatus,
  createCompanyAccount,
  createCompanyUser,
  deleteAccountPermanently,
  deleteCompany,
  getAdminEngagement,
  getAdminOverview,
  getAdminSettings,
  getDocumentFileBlob,
  listAdminAccountActivity,
  listAdminActivity,
  listAdminUploadAlerts,
  listMonitorDocumentRuns,
  listPendingAccounts,
  markAdminUploadAlertRead,
  markAllAdminUploadAlertsRead,
  makeAccountOwner,
  rejectPendingAccount,
  resetAccountPassword,
  updateAdminSettings,
  updateCompany,
  uploadCompanyLogo,
} from "./api";
import { getLocale, translateApiError, translateJobMessage } from "./i18n";
import {
  ENGAGEMENT_WINDOWS,
  daysSince,
  engagementFlags,
  rollupByCompany,
  trendOf,
} from "./engagement";
import {
  assetUrl,
  formatByteSize,
  formatDateTime,
  formatDurationMs,
  formatOwnerLabel,
  formatStatus,
  getSampleBadge,
  rememberPreviewUrl,
  truncateMiddle,
  UI_TEXT_LIMITS,
} from "./utils";

const EMPTY_COMPANY_FORM = {
  company_name: "",
  contact_name: "",
  contact_email: "",
  contact_phone: "",
  address: "",
  notes: "",
  logo_url: "",
  primary_color: "#236b38",
  secondary_color: "#174d2a",
  accent_color: "#ffb13d",
  account_username: "",
  password: "",
};

const EMPTY_COMPANY_USER_FORM = {
  username: "",
  email: "",
  password: "",
};

const ACTIVITY_EVENT_TYPES = [
  "login",
  "upload",
  "reprocess",
  "analysis",
  "report",
  "merge",
  "project_created",
  "value_correction",
  "value_correction_removed",
  "norms_changed",
];

// Columns of the engagement table: the counter in each period's totals.
const ENGAGEMENT_COLUMNS = ["active_days", "uploads", "analyses", "samples_analysed", "reprocesses", "reports"];
const ENGAGEMENT_DETAIL_COUNTERS = [...ENGAGEMENT_COLUMNS, "merges", "projects", "corrections"];
const TREND_ARROWS = { up: "▲", down: "▼", flat: "" };

// One line saying what an activity event was about, for the event cards.
function describeActivity(entry, t) {
  const metadata = entry.metadata || {};
  switch (entry.event_type) {
    case "upload":
    case "reprocess":
      return metadata.original_name ? truncateMiddle(metadata.original_name, 40) : "";
    case "analysis":
    case "report":
      return metadata.sample_count != null
        ? `${metadata.sample_count} ${t("monitor.samples").toLowerCase()}`
        : "";
    case "merge":
      return metadata.project_name || "";
    case "project_created":
      return metadata.name || "";
    case "value_correction":
      return `${metadata.parameter || ""}: ${metadata.original_value ?? "-"} → ${metadata.value ?? "-"}`;
    case "value_correction_removed":
      return metadata.parameter || "";
    case "norms_changed":
      return (metadata.overrides || []).length
        ? truncateMiddle(metadata.overrides.join(", "), 60)
        : t("norms.resetAll");
    default:
      return "";
  }
}

function formatLastActive(value, t) {
  const days = daysSince(value);
  if (days === null) {
    return t("admin.engagement.never");
  }
  if (days === 0) {
    return t("admin.engagement.today");
  }
  return days === 1 ? t("admin.engagement.dayAgo") : t("admin.engagement.daysAgo", { count: days });
}

function dayKey(value) {
  const date = new Date(value);
  return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
}

// A run is flagged for an AI check when a certificate could not be read by any
// parser (route *_flagged); see the AI checks tab. Older runs whose values came
// from the former Gemini fallback (route *_llm / Gemini matcher) count too.
function isAiFallbackRun(run) {
  const route = String(run?.parser_route || "");
  return (
    route.endsWith("_flagged") ||
    route.includes("llm") ||
    run?.matcher_route === "matcher_alias_plus_gemini"
  );
}

function getCompanyEditForm(company) {
  return {
    company_name: company?.name || "",
    contact_name: company?.contact_name || "",
    contact_email: company?.contact_email || "",
    contact_phone: company?.contact_phone || "",
    address: company?.address || "",
    notes: company?.notes || "",
    logo_url: company?.logo_url || "",
    primary_color: company?.primary_color || "#236b38",
    secondary_color: company?.secondary_color || "#174d2a",
    accent_color: company?.accent_color || "#ffb13d",
  };
}

function AdminPage({ language, t, onAdminOverviewLoaded, onDocumentsLoaded, onUploadUnreadCountChange }) {
  const [overview, setOverview] = useState({ companies: [], accounts: [], documents: [] });
  const [uploadAlerts, setUploadAlerts] = useState([]);
  const [activity, setActivity] = useState([]);
  const [activityLoading, setActivityLoading] = useState(true);
  const [activityTypeFilter, setActivityTypeFilter] = useState("all");
  const [activityView, setActivityView] = useState("engagement");
  const [engagement, setEngagement] = useState([]);
  const [engagementLoading, setEngagementLoading] = useState(true);
  const [engagementDays, setEngagementDays] = useState(30);
  const [engagementGroup, setEngagementGroup] = useState("account");
  const [engagementFlagFilter, setEngagementFlagFilter] = useState("all");
  const [engagementSort, setEngagementSort] = useState({ key: "last_active_at", dir: "desc" });
  const [engagementDetail, setEngagementDetail] = useState(null);
  const [engagementTimeline, setEngagementTimeline] = useState([]);
  const [engagementTimelineLoading, setEngagementTimelineLoading] = useState(false);
  const [activeAdminTab, setActiveAdminTab] = useState("uploads");
  const [pendingAccounts, setPendingAccounts] = useState([]);
  // account id -> chosen existing organisation id ("" = approve as a new organisation).
  const [pendingTargets, setPendingTargets] = useState({});
  const [pendingLoading, setPendingLoading] = useState(true);
  const [processingAccountId, setProcessingAccountId] = useState("");
  const [adminSettings, setAdminSettings] = useState(null);
  const [accountStatusFilter, setAccountStatusFilter] = useState("all");
  const [alertCompanyFilter, setAlertCompanyFilter] = useState("all");
  const [alertStatusFilter, setAlertStatusFilter] = useState("all");
  const [alertAiFilter, setAlertAiFilter] = useState("all");
  const [alertRuns, setAlertRuns] = useState([]);
  const [alertRunsLoading, setAlertRunsLoading] = useState(false);
  const [alertSearch, setAlertSearch] = useState("");
  const [expandedAlertCompanies, setExpandedAlertCompanies] = useState(() => new Set());
  const [form, setForm] = useState(EMPTY_COMPANY_FORM);
  const [userForm, setUserForm] = useState(EMPTY_COMPANY_USER_FORM);
  const [editForm, setEditForm] = useState(getCompanyEditForm());
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [selectedAlert, setSelectedAlert] = useState(null);
  const [alertViewer, setAlertViewer] = useState(null);
  const [alertViewerError, setAlertViewerError] = useState("");
  const [loadingAlertPdfId, setLoadingAlertPdfId] = useState("");
  const [selectedCompanyId, setSelectedCompanyId] = useState("");
  const [companyModalTab, setCompanyModalTab] = useState("details");
  const [isLoading, setIsLoading] = useState(true);
  const [alertsLoading, setAlertsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [isEditingCompany, setIsEditingCompany] = useState(false);
  const [isAddingUser, setIsAddingUser] = useState(false);
  const [isUploadingLogo, setIsUploadingLogo] = useState(false);
  const [isUploadingEditLogo, setIsUploadingEditLogo] = useState(false);
  const [deletingCompanyId, setDeletingCompanyId] = useState("");
  const [logoFileName, setLogoFileName] = useState("");
  const [editLogoFileName, setEditLogoFileName] = useState("");
  const [resetPasswords, setResetPasswords] = useState({});
  const [resettingAccountId, setResettingAccountId] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const selectedCompany = overview.companies.find((company) => company.id === selectedCompanyId) || null;
  // Organisations someone already works in; a pending sign-up's own new
  // organisation is not one to add another sign-up to.
  const activeOrganisations = overview.companies.filter(
    (company) =>
      company.kind === "organisation" &&
      overview.accounts.some((account) => account.company_id === company.id && account.status === "approved"),
  );
  const selectedCompanyAccounts = overview.accounts.filter((account) => account.company_id === selectedCompanyId);
  const visibleCompanyAccounts = selectedCompanyAccounts.filter(
    (account) => accountStatusFilter === "all" || account.status === accountStatusFilter,
  );
  const selectedCompanyCanDelete = selectedCompany
    ? !selectedCompanyAccounts.some((account) => account.is_admin)
    : false;
  const unreadAlertCount = uploadAlerts.filter((alert) => !alert.is_read).length;
  const getAlertCompanyId = (alert) => alert.company_id || "admin";
  const getAlertCompanyName = (alert) => alert.company_name || (alert.company_id ? t("common.unknown") : "Admin");
  const getAlertCompanyLogo = (alert) => alert.company_logo_url || (!alert.company_id ? cbcLogoUrl : "");
  const getAlertAccountName = (alert) =>
    alert.account_username || alert.account_email || (alert.company_name ? alert.company_name : "Admin");
  const alertCompanyOptions = useMemo(
    () =>
      Array.from(
        uploadAlerts.reduce((map, alert) => {
          const id = getAlertCompanyId(alert);
          if (!map.has(id)) {
            map.set(id, {
              id,
              name: getAlertCompanyName(alert),
              logo_url: getAlertCompanyLogo(alert),
              count: 0,
            });
          }
          map.get(id).count += 1;
          return map;
        }, new Map()).values(),
      ).sort((a, b) => a.name.localeCompare(b.name)),
    [t, uploadAlerts],
  );
  const filteredUploadAlerts = useMemo(() => {
    const query = alertSearch.trim().toLowerCase();
    return uploadAlerts.filter((alert) => {
      const companyMatches =
        alertCompanyFilter === "all" || getAlertCompanyId(alert) === alertCompanyFilter;
      const status = alert.job_status || alert.document_status || "";
      const statusMatches = alertStatusFilter === "all" || status === alertStatusFilter || alert.document_status === alertStatusFilter;
      const queryMatches =
        !query ||
        [
          alert.document_title,
          alert.original_name,
          getAlertCompanyName(alert),
          getAlertAccountName(alert),
          alert.account_email,
          alert.job_message,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(query);
      const aiMatches =
        alertAiFilter === "all" || (alertAiFilter === "ai") === isAiFallbackRun(alert);
      return companyMatches && statusMatches && queryMatches && aiMatches;
    });
  }, [alertAiFilter, alertCompanyFilter, alertSearch, alertStatusFilter, uploadAlerts]);
  const groupedUploadAlerts = useMemo(() => {
    const groups = filteredUploadAlerts.reduce((map, alert) => {
      const id = getAlertCompanyId(alert);
      if (!map.has(id)) {
        map.set(id, {
          id,
          name: getAlertCompanyName(alert),
          logo_url: getAlertCompanyLogo(alert),
          unread_count: 0,
          alerts: [],
        });
      }
      const group = map.get(id);
      group.alerts.push(alert);
      if (!alert.is_read) {
        group.unread_count += 1;
      }
      return map;
    }, new Map());
    return Array.from(groups.values()).sort((a, b) => {
      if (a.unread_count !== b.unread_count) {
        return b.unread_count - a.unread_count;
      }
      return new Date(b.alerts[0]?.uploaded_at || 0) - new Date(a.alerts[0]?.uploaded_at || 0);
    });
  }, [filteredUploadAlerts, t]);
  const getActivityAccountName = (entry) =>
    entry.account_username || entry.account_email || entry.user_id;
  const filteredActivity = useMemo(
    () =>
      activity.filter(
        (entry) => activityTypeFilter === "all" || entry.event_type === activityTypeFilter,
      ),
    [activity, activityTypeFilter],
  );
  const engagementView = useMemo(() => {
    const base =
      engagementGroup === "company"
        ? rollupByCompany(engagement).map((row) => ({
            ...row,
            name: row.company_name || t("common.unknown"),
            subtitle: t("admin.engagement.accountCount", { count: row.accounts.length }),
          }))
        : engagement.map((row) => ({
            ...row,
            key: `account:${row.user_id}`,
            name: row.username || row.email || row.user_id,
            subtitle: row.company_name || t("common.unknown"),
          }));
    const now = Date.now();
    const rows = base.map((row) => ({ ...row, flags: engagementFlags(row, { days: engagementDays, now }) }));
    const counts = {
      all: rows.length,
      rising: rows.filter((row) => row.flags.rising).length,
      quiet: rows.filter((row) => row.flags.quiet).length,
      isNew: rows.filter((row) => row.flags.isNew).length,
    };
    const visible = rows.filter((row) => engagementFlagFilter === "all" || row.flags[engagementFlagFilter]);
    const { key, dir } = engagementSort;
    const sortValue = (row) => {
      if (key === "name") {
        return row.name.toLowerCase();
      }
      if (key === "last_active_at") {
        return row.last_active_at ? new Date(row.last_active_at).getTime() : -Infinity;
      }
      return row.current[key] || 0;
    };
    visible.sort((a, b) => {
      const left = sortValue(a);
      const right = sortValue(b);
      const order = left < right ? -1 : left > right ? 1 : 0;
      return dir === "asc" ? order : -order;
    });
    return { rows: visible, counts };
  }, [engagement, engagementDays, engagementFlagFilter, engagementGroup, engagementSort, t]);
  const engagementDetailCompany = engagementDetail
    ? overview.companies.find((company) => company.id === engagementDetail.company_id) || null
    : null;
  const engagementTimelineDays = useMemo(() => {
    const dayFormatter = new Intl.DateTimeFormat(getLocale(language), { dateStyle: "full" });
    const days = [];
    for (const entry of engagementTimeline) {
      const key = dayKey(entry.created_at);
      if (days[days.length - 1]?.key !== key) {
        days.push({ key, label: dayFormatter.format(new Date(entry.created_at)), entries: [] });
      }
      days[days.length - 1].entries.push(entry);
    }
    return days;
  }, [engagementTimeline, language]);
  const alertStatusOptions = useMemo(
    () =>
      Array.from(
        new Set(
          uploadAlerts
            .flatMap((alert) => [alert.job_status, alert.document_status])
            .filter(Boolean),
        ),
      ).sort(),
    [uploadAlerts],
  );

  function loadOverview() {
    setIsLoading(true);
    setError("");
    getAdminOverview()
      .then((data) => {
        setOverview(data);
        onDocumentsLoaded?.(data.documents || []);
        onAdminOverviewLoaded?.(data);
      })
      .catch((err) => setError(translateApiError(err.message, language, t)))
      .finally(() => setIsLoading(false));
  }

  function loadUploadAlerts({ background = false } = {}) {
    if (!background) {
      setAlertsLoading(true);
    }
    listAdminUploadAlerts()
      .then((alerts) => {
        setUploadAlerts(alerts);
        onUploadUnreadCountChange?.((alerts || []).filter((alert) => !alert.is_read).length);
      })
      .catch((err) => setError(translateApiError(err.message, language, t)))
      .finally(() => setAlertsLoading(false));
  }

  function loadActivity({ background = false } = {}) {
    if (!background) {
      setActivityLoading(true);
    }
    listAdminActivity()
      .then((rows) => setActivity(rows || []))
      .catch((err) => setError(translateApiError(err.message, language, t)))
      .finally(() => setActivityLoading(false));
  }

  function loadEngagement(days = engagementDays) {
    setEngagementLoading(true);
    getAdminEngagement(days)
      .then((rows) => setEngagement(rows || []))
      .catch((err) => setError(translateApiError(err.message, language, t)))
      .finally(() => setEngagementLoading(false));
  }

  function sortEngagementBy(key) {
    setEngagementSort((current) =>
      current.key === key
        ? { key, dir: current.dir === "asc" ? "desc" : "asc" }
        : { key, dir: key === "name" ? "asc" : "desc" },
    );
  }

  function loadPendingAccounts({ background = false } = {}) {
    if (!background) {
      setPendingLoading(true);
    }
    listPendingAccounts()
      .then((rows) => setPendingAccounts(rows || []))
      .catch((err) => setError(translateApiError(err.message, language, t)))
      .finally(() => setPendingLoading(false));
  }

  useEffect(loadOverview, []);
  useEffect(() => {
    loadUploadAlerts();
    const timer = window.setInterval(() => {
      if (!document.hidden) {
        loadUploadAlerts({ background: true });
      }
    }, 60000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(loadActivity, []);
  // Loaded only once the Activity tab is open: it is the one admin view that
  // scans the whole activity log.
  useEffect(() => {
    if (activeAdminTab === "activity") {
      loadEngagement(engagementDays);
    }
  }, [activeAdminTab, engagementDays]);
  useEffect(() => {
    if (!engagementDetail) {
      setEngagementTimeline([]);
      return undefined;
    }
    let cancelled = false;
    const userIds = engagementDetail.accounts
      ? engagementDetail.accounts.map((account) => account.user_id)
      : [engagementDetail.user_id];
    setEngagementTimelineLoading(true);
    Promise.all(userIds.map((userId) => listAdminAccountActivity(userId)))
      .then((lists) => {
        if (!cancelled) {
          const merged = lists
            .flat()
            .sort((a, b) => new Date(b.created_at) - new Date(a.created_at))
            .slice(0, 300);
          setEngagementTimeline(merged);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(translateApiError(err.message, language, t));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setEngagementTimelineLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [engagementDetail?.key]);
  useEffect(loadPendingAccounts, []);
  useEffect(() => {
    getAdminSettings()
      .then(setAdminSettings)
      .catch(() => setAdminSettings(null));
  }, []);

  useEffect(() => {
    const documentId = selectedAlert?.document_id;
    if (!documentId) {
      setAlertRuns([]);
      return undefined;
    }
    let cancelled = false;
    setAlertRunsLoading(true);
    listMonitorDocumentRuns(documentId)
      .then((runs) => {
        if (!cancelled) {
          setAlertRuns(runs || []);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAlertRuns([]);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setAlertRunsLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selectedAlert?.document_id]);

  useEffect(() => {
    return () => {
      if (alertViewer?.url) {
        URL.revokeObjectURL(alertViewer.url);
      }
    };
  }, [alertViewer]);

  useEffect(() => {
    if (!selectedCompany || isEditingCompany) {
      return;
    }
    setEditForm(getCompanyEditForm(selectedCompany));
  }, [isEditingCompany, selectedCompany]);

  function updateField(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  function updateEditField(field, value) {
    setEditForm((current) => ({ ...current, [field]: value }));
  }

  function updateResetPassword(accountId, value) {
    setResetPasswords((current) => ({ ...current, [accountId]: value }));
  }

  function updateUserField(field, value) {
    setUserForm((current) => ({ ...current, [field]: value }));
  }

  function openCreateModal() {
    setForm(EMPTY_COMPANY_FORM);
    setLogoFileName("");
    setError("");
    setMessage("");
    setIsCreateModalOpen(true);
  }

  function openCompanyModal(companyId, tab = "details") {
    const company = overview.companies.find((item) => item.id === companyId);
    setSelectedCompanyId(companyId);
    setCompanyModalTab(tab);
    setUserForm(EMPTY_COMPANY_USER_FORM);
    setEditForm(getCompanyEditForm(company));
    setEditLogoFileName("");
    setIsEditingCompany(false);
    setError("");
    setMessage("");
  }

  function closeCompanyModal() {
    setSelectedCompanyId("");
    setCompanyModalTab("details");
    setUserForm(EMPTY_COMPANY_USER_FORM);
    setEditForm(getCompanyEditForm());
    setEditLogoFileName("");
    setIsEditingCompany(false);
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setMessage("");
    setIsSaving(true);
    try {
      await createCompanyAccount(form);
      setForm(EMPTY_COMPANY_FORM);
      setLogoFileName("");
      setMessage(t("admin.created"));
      setIsCreateModalOpen(false);
      loadOverview();
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsSaving(false);
    }
  }

  async function handleResetPassword(accountId) {
    const nextPassword = resetPasswords[accountId] || "";
    if (nextPassword.length < 8) {
      setError(t("admin.passwordResetTooShort"));
      return;
    }
    setError("");
    setMessage("");
    setResettingAccountId(accountId);
    try {
      await resetAccountPassword(accountId, nextPassword);
      setMessage(t("admin.passwordResetDone"));
      setResetPasswords((current) => ({ ...current, [accountId]: "" }));
      loadOverview();
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setResettingAccountId("");
    }
  }

  async function handleAddCompanyUser(event) {
    event.preventDefault();
    if (!selectedCompanyId) {
      return;
    }
    setError("");
    setMessage("");
    setIsAddingUser(true);
    try {
      await createCompanyUser(selectedCompanyId, userForm);
      setUserForm(EMPTY_COMPANY_USER_FORM);
      setMessage(t("admin.userCreated"));
      loadOverview();
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsAddingUser(false);
    }
  }

  async function handleLogoUpload(file) {
    if (!file) {
      return;
    }
    setError("");
    setIsUploadingLogo(true);
    try {
      const uploaded = await uploadCompanyLogo(file);
      updateField("logo_url", uploaded.logo_url || "");
      setLogoFileName(file.name);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
      setLogoFileName("");
    } finally {
      setIsUploadingLogo(false);
    }
  }

  async function handleEditLogoUpload(file) {
    if (!file) {
      return;
    }
    setError("");
    setIsUploadingEditLogo(true);
    try {
      const uploaded = await uploadCompanyLogo(file);
      updateEditField("logo_url", uploaded.logo_url || "");
      setEditLogoFileName(file.name);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
      setEditLogoFileName("");
    } finally {
      setIsUploadingEditLogo(false);
    }
  }

  async function handleUpdateCompany(event) {
    event.preventDefault();
    if (!selectedCompanyId) {
      return;
    }
    setError("");
    setMessage("");
    setIsSaving(true);
    try {
      await updateCompany(selectedCompanyId, editForm);
      setMessage(t("admin.updated"));
      setIsEditingCompany(false);
      loadOverview();
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsSaving(false);
    }
  }

  async function handleDeleteCompany(company) {
    const confirmed = window.confirm(t("admin.deleteCompanyConfirm", { name: company.name }));
    if (!confirmed) {
      return;
    }

    setError("");
    setMessage("");
    setDeletingCompanyId(company.id);
    try {
      await deleteCompany(company.id);
      setMessage(t("admin.deleted"));
      if (selectedCompanyId === company.id) {
        closeCompanyModal();
      }
      if (selectedAlert?.company_id === company.id) {
        setSelectedAlert(null);
      }
      if (alertViewer?.alert?.company_id === company.id) {
        closeAlertViewer();
      }
      loadOverview();
      loadUploadAlerts({ background: true });
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setDeletingCompanyId("");
    }
  }

  async function openAlertPdf(alert) {
    setAlertViewerError("");
    setLoadingAlertPdfId(alert.document_id);
    try {
      await markAdminUploadAlertRead(alert.document_id);
      setUploadAlerts((current) => {
        const next = current.map((item) =>
          item.document_id === alert.document_id ? { ...item, is_read: true } : item,
        );
        onUploadUnreadCountChange?.(next.filter((item) => !item.is_read).length);
        return next;
      });
      const blob = await getDocumentFileBlob(alert.document_id);
      const url = URL.createObjectURL(blob);
      setSelectedAlert(null);
      setAlertViewer({ alert: { ...alert, is_read: true }, url });
    } catch (err) {
      setAlertViewerError(translateApiError(err.message, language, t));
    } finally {
      setLoadingAlertPdfId("");
    }
  }

  function closeAlertViewer() {
    if (alertViewer?.url) {
      URL.revokeObjectURL(alertViewer.url);
    }
    setAlertViewer(null);
  }

  async function openAlertDetail(alert) {
    try {
      await markAdminUploadAlertRead(alert.document_id);
      const nextAlert = { ...alert, is_read: true };
      setUploadAlerts((current) => {
        const next = current.map((item) =>
          item.document_id === alert.document_id ? { ...item, is_read: true } : item,
        );
        onUploadUnreadCountChange?.(next.filter((item) => !item.is_read).length);
        return next;
      });
      setSelectedAlert(nextAlert);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    }
  }

  async function handleApprovePendingAccount(accountId) {
    setError("");
    setMessage("");
    setProcessingAccountId(accountId);
    try {
      await approvePendingAccount(accountId, pendingTargets[accountId] || "");
      setMessage(t("admin.pending.approved"));
      loadPendingAccounts({ background: true });
      loadOverview();
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setProcessingAccountId("");
    }
  }

  async function handleVerificationSwitch(enabled) {
    setError("");
    setMessage("");
    try {
      setAdminSettings(await updateAdminSettings({ email_verification_required: enabled }));
      setMessage(t("admin.settings.saved"));
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    }
  }

  // action: "pause", "remove", "restore", "owner" or "erase".
  async function handleAccountAction(account, action) {
    if (action === "pause" && !window.confirm(t("admin.account.confirmPause", { email: account.email }))) {
      return;
    }
    if (action === "remove" && !window.confirm(t("admin.account.confirmRemove", { email: account.email }))) {
      return;
    }
    let confirmEmail = "";
    if (action === "erase") {
      confirmEmail = window.prompt(t("admin.account.erasePrompt", { email: account.email })) || "";
      if (!confirmEmail) {
        return;
      }
    }
    setError("");
    setMessage("");
    setProcessingAccountId(account.id);
    try {
      if (action === "erase") {
        await deleteAccountPermanently(account.id, confirmEmail);
        setMessage(t("admin.account.erased"));
      } else if (action === "owner") {
        await makeAccountOwner(account.id);
        setMessage(t("admin.account.done"));
      } else {
        await changeAccountStatus(account.id, action);
        setMessage(t("admin.account.done"));
      }
      loadOverview();
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setProcessingAccountId("");
    }
  }

  async function handleRejectPendingAccount(accountId) {
    const confirmed = window.confirm(t("admin.pending.confirmReject"));
    if (!confirmed) {
      return;
    }
    setError("");
    setMessage("");
    setProcessingAccountId(accountId);
    try {
      await rejectPendingAccount(accountId);
      setMessage(t("admin.pending.rejected"));
      loadPendingAccounts({ background: true });
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setProcessingAccountId("");
    }
  }

  async function handleMarkAllAlertsRead() {
    try {
      await markAllAdminUploadAlertsRead();
      setUploadAlerts((current) => {
        const next = current.map((item) => ({ ...item, is_read: true }));
        onUploadUnreadCountChange?.(0);
        return next;
      });
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    }
  }

  function toggleAlertCompany(companyId) {
    setExpandedAlertCompanies((current) => {
      const next = new Set(current);
      if (next.has(companyId)) {
        next.delete(companyId);
      } else {
        next.add(companyId);
      }
      return next;
    });
  }

  return (
    <section className="page-grid admin-grid">
      <div className="upload-studio-header page-header">
        <div>
          <h1>{t("admin.title")}</h1>
          <p>{t("admin.body")}</p>
        </div>
      </div>

      <div className="admin-page-tabs" role="tablist" aria-label={t("admin.title")}>
        <button className={activeAdminTab === "uploads" ? "active" : ""} type="button" onClick={() => setActiveAdminTab("uploads")}>
          {t("admin.recentUploads")}
          {unreadAlertCount > 0 && <span>{unreadAlertCount}</span>}
        </button>
        <button className={activeAdminTab === "accounts" ? "active" : ""} type="button" onClick={() => setActiveAdminTab("accounts")}>
          {t("admin.accounts")}
        </button>
        <button className={activeAdminTab === "pending" ? "active" : ""} type="button" onClick={() => setActiveAdminTab("pending")}>
          {t("admin.pending.tab")}
          {pendingAccounts.length > 0 && <span>{pendingAccounts.length}</span>}
        </button>
        <button className={activeAdminTab === "activity" ? "active" : ""} type="button" onClick={() => setActiveAdminTab("activity")}>
          {t("admin.activity.tab")}
        </button>
        <button className={activeAdminTab === "ai" ? "active" : ""} type="button" onClick={() => setActiveAdminTab("ai")}>
          {t("admin.aiChecks.tab")}
        </button>
      </div>

      {activeAdminTab === "ai" && <AdminAIChecks language={language} t={t} />}

      {activeAdminTab === "uploads" && (
      <div className="panel admin-alert-panel">
        <div className="file-panel-heading">
          <div>
            <span className="eyebrow">{t("admin.uploadAlerts")}</span>
            <h2>{t("admin.recentUploads")}</h2>
          </div>
          <div className="file-panel-actions">
            <span>{unreadAlertCount} {t("admin.unread").toLowerCase()}</span>
            {unreadAlertCount > 0 && (
              <button className="secondary-action inline" type="button" onClick={handleMarkAllAlertsRead}>
                {t("admin.clearAllUnread")}
              </button>
            )}
            <button className="secondary-action inline" type="button" onClick={() => loadUploadAlerts()}>
              <Icon name="refresh" />
              {alertsLoading ? t("common.loading") : t("admin.refresh")}
            </button>
          </div>
        </div>
        <div className="file-filter-bar admin-alert-filters">
          <label className="file-search-field">
            <Icon name="search" />
            <input value={alertSearch} onChange={(event) => setAlertSearch(event.target.value)} placeholder={t("admin.searchUploads")} />
          </label>
          <FilterSelect
            label={t("admin.companyName")}
            value={alertCompanyFilter}
            onChange={setAlertCompanyFilter}
            options={[
              { value: "all", label: t("admin.allCompanies") },
              ...alertCompanyOptions.map((company) => ({
                value: company.id,
                label: `${company.name} (${company.count})`,
              })),
            ]}
          />
          <FilterSelect
            label={t("files.filterStatus")}
            value={alertStatusFilter}
            onChange={setAlertStatusFilter}
            options={[
              { value: "all", label: t("files.allStatuses") },
              ...alertStatusOptions.map((status) => ({
                value: status,
                label: formatStatus(status, t),
              })),
            ]}
          />
          <FilterSelect
            label={t("monitor.apiUsed")}
            value={alertAiFilter}
            onChange={setAlertAiFilter}
            options={[
              { value: "all", label: t("admin.ai.all") },
              { value: "ai", label: t("admin.ai.used") },
              { value: "none", label: t("admin.ai.notUsed") },
            ]}
          />
        </div>
        <div className="admin-alert-list">
          {groupedUploadAlerts.map((group) => (
            <section className="admin-alert-company-group" key={group.id}>
              <button
                className="admin-alert-company-head"
                type="button"
                aria-expanded={expandedAlertCompanies.has(group.id)}
                onClick={() => toggleAlertCompany(group.id)}
              >
                <div className="admin-company-brand">
                  {group.logo_url ? <img src={group.logo_url} alt="" /> : <span>{getSampleBadge(group.name)}</span>}
                  <div>
                    <strong>{group.name}</strong>
                    <small>{group.alerts.length} {t("admin.reports").toLowerCase()} - {group.unread_count} {t("admin.unread").toLowerCase()}</small>
                  </div>
                </div>
                <span className="admin-alert-company-toggle">
                  <Icon name="chevron" />
                </span>
              </button>
              {expandedAlertCompanies.has(group.id) && (
              <div className="admin-alert-company-list">
                {group.alerts.map((alert) => (
                  <article className={alert.is_read ? "admin-alert-card" : "admin-alert-card unread"} key={alert.document_id}>
                    <div className="admin-alert-main">
                      <div className="admin-alert-pills">
                        <span className={`status-pill status-${alert.document_status}`}>{formatStatus(alert.document_status, t)}</span>
                        {isAiFallbackRun(alert) && (
                          <span className="status-pill status-ai" title={t("admin.ai.used")}>AI</span>
                        )}
                      </div>
                      <div>
                        <strong title={alert.document_title}>{truncateMiddle(alert.document_title || alert.original_name, 52)}</strong>
                        <small>
                          {getAlertAccountName(alert)} - {formatDateTime(alert.uploaded_at, language)} - {formatByteSize(alert.file_size, language, t)}
                        </small>
                      </div>
                    </div>
                    <div className="admin-alert-analysis">
                      <span className={alert.is_read ? "admin-alert-unread is-read" : "admin-alert-unread"}>
                        <i aria-hidden="true" />
                        {t("admin.unread")}
                      </span>
                      {alert.project_name && <span>{t("files.project")}: {alert.project_name}</span>}
                      <span>{alert.sample_count} {t("monitor.samples").toLowerCase()}</span>
                      <span>{alert.raw_parameter_count} {t("monitor.rows").toLowerCase()}</span>
                      <span>{alert.scored_parameter_count} {t("admin.scored").toLowerCase()}</span>
                    </div>
                    <div className="admin-alert-actions">
                      <button className="secondary-action inline" type="button" onClick={() => openAlertDetail(alert)}>
                        {t("admin.viewAnalysis")}
                      </button>
                      <button
                        className="primary-action inline"
                        disabled={loadingAlertPdfId === alert.document_id}
                        type="button"
                        onClick={() => openAlertPdf(alert)}
                      >
                        <Icon name="eye" />
                        {loadingAlertPdfId === alert.document_id ? t("common.loading") : t("files.viewPdf")}
                      </button>
                    </div>
                  </article>
                ))}
              </div>
              )}
            </section>
          ))}
        </div>
        {!filteredUploadAlerts.length && !alertsLoading && <p className="muted">{t("admin.noUploadAlerts")}</p>}
        {alertViewerError && <p className="error-text">{alertViewerError}</p>}
      </div>
      )}

      {activeAdminTab === "accounts" && adminSettings && (
      <div className="panel admin-signup-settings">
        <span className="eyebrow">{t("admin.settings.title")}</span>
        <label className="agreement-check">
          <input
            type="checkbox"
            checked={adminSettings.email_verification_required}
            onChange={(event) => handleVerificationSwitch(event.target.checked)}
          />
          <span>{t("admin.settings.verification")}</span>
        </label>
        <p className="field-hint muted">{t("admin.settings.verificationHint")}</p>
        {!adminSettings.mail_configured && <p className="field-hint muted">{t("admin.settings.mailMissing")}</p>}
      </div>
      )}

      {activeAdminTab === "accounts" && (
      <div className="panel admin-overview-panel">
        <div className="file-panel-heading">
          <div>
            <span className="eyebrow">{t("admin.companies")}</span>
            <h2>{t("admin.accounts")}</h2>
          </div>
          <div className="file-panel-actions">
            <button className="primary-action inline" type="button" onClick={openCreateModal}>
              {t("admin.create")}
            </button>
            <button className="secondary-action inline" type="button" onClick={loadOverview}>
              <Icon name="refresh" />
              {isLoading ? t("common.loading") : t("admin.refresh")}
            </button>
          </div>
        </div>
        <div className="admin-company-list">
          {overview.companies.map((company) => {
            const companyAccounts = overview.accounts.filter((account) => account.company_id === company.id);
            const isDeletingCompany = deletingCompanyId === company.id;
            const canDeleteCompany = !companyAccounts.some((account) => account.is_admin);

            return (
              <article className={isDeletingCompany ? "admin-company-card is-deleting" : "admin-company-card"} key={company.id}>
                <button
                  className="admin-company-button admin-company-main"
                  type="button"
                  onClick={() => openCompanyModal(company.id)}
                  disabled={isDeletingCompany}
                >
                  <div className="admin-company-brand">
                    {company.logo_url ? <img src={company.logo_url} alt="" /> : <span>{getSampleBadge(company.name)}</span>}
                    <div>
                      <strong>{company.name}</strong>
                      <small>{company.contact_name || company.contact_email || "-"}</small>
                    </div>
                  </div>
                  <div className="admin-swatches">
                    {[company.primary_color, company.secondary_color, company.accent_color].map((color) => (
                      <i key={color} style={{ backgroundColor: color }} title={color} />
                    ))}
                  </div>
                  <dl>
                    <div><dt>{t("admin.contactEmail")}</dt><dd>{company.contact_email || "-"}</dd></div>
                    <div><dt>{t("admin.contactPhone")}</dt><dd>{company.contact_phone || "-"}</dd></div>
                    <div><dt>{t("admin.users")}</dt><dd>{companyAccounts.length}</dd></div>
                    <div><dt>{t("admin.reports")}</dt><dd>{company.document_count}</dd></div>
                  </dl>
                  <div className="admin-company-summary">
                    <span>{companyAccounts.map((account) => account.username || account.email).slice(0, 2).join(", ") || "-"}</span>
                    <strong>{t("admin.openCompany")}</strong>
                  </div>
                </button>
                {canDeleteCompany && (
                  <button
                    aria-label={t("admin.deleteCompany")}
                    className="card-delete-button admin-company-delete"
                    disabled={isDeletingCompany}
                    type="button"
                    onClick={() => handleDeleteCompany(company)}
                    title={t("admin.deleteCompany")}
                  >
                    {isDeletingCompany ? (
                      <span className="button-spinner dark" aria-hidden="true" />
                    ) : (
                      <span className="card-delete-x" aria-hidden="true" />
                    )}
                  </button>
                )}
              </article>
            );
          })}
        </div>
        {!overview.companies.length && !isLoading && <p className="muted">{t("admin.emptyCompanies")}</p>}
      </div>
      )}

      {activeAdminTab === "pending" && (
      <div className="panel admin-overview-panel">
        <div className="file-panel-heading">
          <div>
            <span className="eyebrow">{t("admin.pending.tab")}</span>
            <h2>{t("admin.pending.title")}</h2>
          </div>
          <div className="file-panel-actions">
            <button className="secondary-action inline" type="button" onClick={() => loadPendingAccounts()}>
              <Icon name="refresh" />
              {pendingLoading ? t("common.loading") : t("admin.refresh")}
            </button>
          </div>
        </div>
        <div className="admin-user-list">
          {pendingAccounts.map((account) => (
            <article className="admin-user-card admin-pending-card" key={account.id}>
              <div className="admin-company-brand">
                {account.company_logo_url ? (
                  <img src={account.company_logo_url} alt="" />
                ) : (
                  <span>{getSampleBadge(account.company_name || account.username || "")}</span>
                )}
                <div>
                  <strong>{account.display_name || account.username || account.email}</strong>
                  <small>{account.email}</small>
                  <small>
                    {account.invited_by
                      ? t("admin.pending.joining", { company: account.company_name, name: account.invited_by })
                      : t("admin.pending.newOrganisation", { company: account.company_name || t("common.unknown") })}
                  </small>
                  <small>{formatDateTime(account.created_at, language)}</small>
                </div>
              </div>
              <div className="inline-actions">
                <button
                  className="secondary-action inline"
                  disabled={processingAccountId === account.id}
                  type="button"
                  onClick={() => handleRejectPendingAccount(account.id)}
                >
                  {t("admin.pending.reject")}
                </button>
                <button
                  className="primary-action inline"
                  disabled={processingAccountId === account.id}
                  type="button"
                  onClick={() => handleApprovePendingAccount(account.id)}
                >
                  {processingAccountId === account.id ? t("admin.saving") : t("admin.pending.approve")}
                </button>
              </div>
              {account.new_organisation ? (
                <PendingOrganisationChoice
                  account={account}
                  organisations={activeOrganisations.filter((company) => company.id !== account.company_id)}
                  value={pendingTargets[account.id] || ""}
                  onChange={(companyId) => setPendingTargets((current) => ({ ...current, [account.id]: companyId }))}
                  t={t}
                />
              ) : null}
            </article>
          ))}
        </div>
        {!pendingAccounts.length && !pendingLoading && <p className="muted">{t("admin.pending.empty")}</p>}
      </div>
      )}

      {message && <p className="success-text">{message}</p>}
      {error && <p className="error-text">{error}</p>}

      {selectedAlert && (
        <div className="modal-backdrop admin-company-backdrop" role="presentation">
          <div className="modal-card modal-wide admin-upload-modal" role="dialog" aria-modal="true">
            <div className="modal-header">
              <div>
                <span className="eyebrow">{getAlertCompanyName(selectedAlert)}</span>
                <h2>{selectedAlert.document_title || selectedAlert.original_name}</h2>
              </div>
              <button className="secondary-action inline" type="button" onClick={() => setSelectedAlert(null)}>
                {t("common.close")}
              </button>
            </div>
            <div className="admin-upload-detail-grid">
              <div><span>{t("admin.companyName")}</span><strong>{getAlertCompanyName(selectedAlert)}</strong></div>
              <div><span>{t("admin.username")}</span><strong>{getAlertAccountName(selectedAlert)}</strong></div>
              <div><span>{t("files.project")}</span><strong>{selectedAlert.project_name || "-"}</strong></div>
              <div><span>{t("files.uploaded")}</span><strong>{formatDateTime(selectedAlert.uploaded_at, language)}</strong></div>
              <div><span>{t("monitor.status")}</span><strong>{formatStatus(selectedAlert.job_status || selectedAlert.document_status, t)}</strong></div>
              <div><span>{t("monitor.parserRoute")}</span><strong>{t(`monitor.route.${selectedAlert.parser_route || "unknown"}`)}</strong></div>
              <div><span>{t("monitor.matcherRoute")}</span><strong>{t(`monitor.route.${selectedAlert.matcher_route || "unknown"}`)}</strong></div>
              <div><span>{t("monitor.samples")}</span><strong>{selectedAlert.sample_count}</strong></div>
              <div><span>{t("monitor.rows")}</span><strong>{selectedAlert.raw_parameter_count}</strong></div>
              <div><span>{t("admin.scored")}</span><strong>{selectedAlert.scored_parameter_count}</strong></div>
              <div><span>{t("monitor.duration")}</span><strong>{formatDurationMs(selectedAlert.run_duration_ms, language)}</strong></div>
            </div>
            {selectedAlert.job_message && <p className="muted">{translateJobMessage(selectedAlert.job_message, language, t)}</p>}
            {selectedAlert.job_error && <pre className="job-error">{selectedAlert.job_error}</pre>}
            {alertRuns.length > 1 && (
              <div className="admin-run-history">
                <h3>{t("monitor.documentHistory")}</h3>
                <div className="data-table-shell">
                <div className="table-scroll">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>{t("files.uploaded")}</th>
                        <th>{t("monitor.status")}</th>
                        <th>{t("monitor.parserRoute")}</th>
                        <th>{t("monitor.matcherRoute")}</th>
                        <th>{t("monitor.duration")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {alertRuns.map((run) => (
                        <tr key={run.id} className={run.id === selectedAlert.run_id ? "is-active" : ""}>
                          <td>{formatDateTime(run.created_at, language)}</td>
                          <td>{formatStatus(run.status, t)}</td>
                          <td>{t(`monitor.route.${run.parser_route || "unknown"}`)}</td>
                          <td>{t(`monitor.route.${run.matcher_route || "unknown"}`)}</td>
                          <td className="number">{formatDurationMs(run.duration_ms, language)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                </div>
              </div>
            )}
            {alertRunsLoading && !alertRuns.length && <p className="muted">{t("common.loading")}</p>}
            <div className="modal-actions inline-actions">
              <button className="secondary-action inline" type="button" onClick={() => openAlertPdf(selectedAlert)}>
                <Icon name="eye" />
                {t("files.viewPdf")}
              </button>
              <button className="primary-action inline" type="button" onClick={() => setSelectedAlert(null)}>
                {t("common.close")}
              </button>
            </div>
          </div>
        </div>
      )}

      {alertViewer && (
        <div className="modal-backdrop admin-company-backdrop" role="presentation">
          <div className="modal-card pdf-viewer-modal" role="dialog" aria-modal="true">
            <div className="modal-header">
              <div>
                <span className="eyebrow">{getAlertCompanyName(alertViewer.alert)}</span>
                <h2>{alertViewer.alert.document_title || alertViewer.alert.original_name}</h2>
              </div>
              <button className="ghost-action" type="button" onClick={closeAlertViewer}>
                {t("common.close")}
              </button>
            </div>
            <div className="pdf-frame-shell">
              <iframe src={alertViewer.url} title={alertViewer.alert.document_title || alertViewer.alert.original_name} />
            </div>
          </div>
        </div>
      )}

      {isCreateModalOpen && (
        <div className="modal-backdrop admin-company-backdrop" role="presentation">
          <div className="modal-card modal-wide admin-modal admin-create-modal" role="dialog" aria-modal="true">
            <div className="modal-header">
              <div>
                <span className="eyebrow">{t("admin.create")}</span>
                <h2>{t("admin.companyName")}</h2>
              </div>
              <button className="secondary-action inline" type="button" onClick={() => setIsCreateModalOpen(false)}>
                {t("common.close")}
              </button>
            </div>

            <form className="admin-modal-form" onSubmit={handleSubmit}>
              <div className="admin-form-grid">
                <label className="field-label">
                  {t("admin.companyName")}
                  <input value={form.company_name} onChange={(event) => updateField("company_name", event.target.value)} required />
                </label>
                <label className="field-label">
                  {t("admin.accountUsername")}
                  <input value={form.account_username} onChange={(event) => updateField("account_username", event.target.value)} required />
                </label>
                <label className="field-label">
                  {t("admin.password")}
                  <input type="password" minLength={8} value={form.password} onChange={(event) => updateField("password", event.target.value)} required />
                </label>
                <label className="field-label">
                  {t("admin.contactName")}
                  <input value={form.contact_name} onChange={(event) => updateField("contact_name", event.target.value)} />
                </label>
                <label className="field-label">
                  {t("admin.contactEmail")}
                  <input type="email" value={form.contact_email} onChange={(event) => updateField("contact_email", event.target.value)} />
                </label>
                <label className="field-label admin-logo-upload">
                  {t("admin.logoFile")}
                  <input
                    accept="image/png,image/jpeg,image/webp,image/svg+xml"
                    type="file"
                    onChange={(event) => handleLogoUpload(event.target.files?.[0])}
                  />
                  <small>
                    {isUploadingLogo
                      ? t("admin.logoUploading")
                      : logoFileName || t("admin.logoFileHint")}
                  </small>
                </label>
                <label className="field-label admin-notes">
                  {t("admin.notes")}
                  <textarea value={form.notes} onChange={(event) => updateField("notes", event.target.value)} />
                </label>
              </div>

              <div className="admin-theme-row">
                {[
                  ["primary_color", "admin.primaryColor"],
                  ["secondary_color", "admin.secondaryColor"],
                  ["accent_color", "admin.accentColor"],
                ].map(([field, labelKey]) => (
                  <label className="admin-color-field" key={field}>
                    <span>{t(labelKey)}</span>
                    <input type="color" value={form[field]} onChange={(event) => updateField(field, event.target.value)} />
                    <code>{form[field]}</code>
                  </label>
                ))}
              </div>
              <div className="modal-actions inline-actions">
                <button className="secondary-action inline" type="button" onClick={() => setIsCreateModalOpen(false)}>
                  {t("common.close")}
                </button>
                <button className="primary-action inline" disabled={isSaving} type="submit">
                  {isSaving ? t("admin.saving") : t("admin.save")}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {selectedCompany && (
        <div className="modal-backdrop admin-company-backdrop" role="presentation">
          <div className="modal-card modal-wide admin-company-modal" role="dialog" aria-modal="true">
            <div className="modal-header">
              <div className="admin-company-modal-title">
                {selectedCompany.logo_url ? <img src={selectedCompany.logo_url} alt="" /> : <span>{getSampleBadge(selectedCompany.name)}</span>}
                <div>
                  <span className="eyebrow">{t("admin.instance")}</span>
                  <h2>{selectedCompany.name}</h2>
                </div>
              </div>
              <div className="inline-actions">
                {selectedCompanyCanDelete && (
                  <button
                    className="card-delete-button admin-company-modal-delete"
                    disabled={deletingCompanyId === selectedCompany.id}
                    type="button"
                    onClick={() => handleDeleteCompany(selectedCompany)}
                    title={t("admin.deleteCompany")}
                    aria-label={t("admin.deleteCompany")}
                  >
                    {deletingCompanyId === selectedCompany.id ? (
                      <span className="button-spinner dark" aria-hidden="true" />
                    ) : (
                      <span className="card-delete-x" aria-hidden="true" />
                    )}
                  </button>
                )}
                <button className="secondary-action inline" type="button" onClick={closeCompanyModal}>
                  {t("common.close")}
                </button>
              </div>
            </div>

            <div className="admin-modal-tabs" role="tablist" aria-label={t("admin.instance")}>
              <button className={companyModalTab === "details" ? "active" : ""} type="button" onClick={() => setCompanyModalTab("details")}>
                {t("admin.details")}
              </button>
              <button className={companyModalTab === "users" ? "active" : ""} type="button" onClick={() => setCompanyModalTab("users")}>
                {t("admin.users")}
              </button>
            </div>

            {companyModalTab === "details" ? (
              <div className="admin-company-modal-body">
                <div className="admin-details-toolbar">
                  <div className="admin-details-stats">
                    <span>{selectedCompanyAccounts.length} {t("admin.users").toLowerCase()}</span>
                    <span>{selectedCompany.document_count} {t("admin.reports").toLowerCase()}</span>
                  </div>
                  {!isEditingCompany ? (
                    <button className="secondary-action inline" type="button" onClick={() => setIsEditingCompany(true)}>
                      {t("admin.edit")}
                    </button>
                  ) : (
                    <div className="inline-actions">
                      <button
                        className="secondary-action inline"
                        type="button"
                        onClick={() => {
                          setEditForm(getCompanyEditForm(selectedCompany));
                          setEditLogoFileName("");
                          setIsEditingCompany(false);
                        }}
                      >
                        {t("admin.cancel")}
                      </button>
                      <button className="primary-action inline" form="company-edit-form" disabled={isSaving} type="submit">
                        {isSaving ? t("admin.saving") : t("admin.saveChanges")}
                      </button>
                    </div>
                  )}
                </div>

                {!isEditingCompany ? (
                  <>
                    <div className="admin-detail-grid">
                      <div><span>{t("admin.contactName")}</span><strong>{selectedCompany.contact_name || "-"}</strong></div>
                      <div><span>{t("admin.contactEmail")}</span><strong>{selectedCompany.contact_email || "-"}</strong></div>
                      <div><span>{t("admin.contactPhone")}</span><strong>{selectedCompany.contact_phone || "-"}</strong></div>
                      <div><span>{t("admin.address")}</span><strong>{selectedCompany.address || "-"}</strong></div>
                      <div><span>{t("admin.users")}</span><strong>{selectedCompanyAccounts.length}</strong></div>
                      <div><span>{t("admin.reports")}</span><strong>{selectedCompany.document_count}</strong></div>
                    </div>
                    <div className="admin-theme-row">
                      {[
                        ["primary", selectedCompany.primary_color],
                        ["secondary", selectedCompany.secondary_color],
                        ["accent", selectedCompany.accent_color],
                      ].map(([key, color]) => (
                        <label className="admin-color-field" key={key}>
                          <span>{color}</span>
                          <input type="color" value={color} readOnly />
                          <code>{color}</code>
                        </label>
                      ))}
                    </div>
                    <div className="admin-notes-panel">
                      <span>{t("admin.notes")}</span>
                      <p>{selectedCompany.notes || "-"}</p>
                    </div>
                  </>
                ) : (
                  <form className="admin-modal-form" id="company-edit-form" onSubmit={handleUpdateCompany}>
                    <div className="admin-form-grid">
                      <label className="field-label">
                        {t("admin.companyName")}
                        <input value={editForm.company_name} onChange={(event) => updateEditField("company_name", event.target.value)} required />
                      </label>
                      <label className="field-label">
                        {t("admin.contactName")}
                        <input value={editForm.contact_name} onChange={(event) => updateEditField("contact_name", event.target.value)} />
                      </label>
                      <label className="field-label">
                        {t("admin.contactEmail")}
                        <input type="email" value={editForm.contact_email} onChange={(event) => updateEditField("contact_email", event.target.value)} />
                      </label>
                      <label className="field-label">
                        {t("admin.contactPhone")}
                        <input value={editForm.contact_phone} onChange={(event) => updateEditField("contact_phone", event.target.value)} />
                      </label>
                      <label className="field-label admin-logo-upload">
                        {t("admin.logoFile")}
                        <input
                          accept="image/png,image/jpeg,image/webp,image/svg+xml"
                          type="file"
                          onChange={(event) => handleEditLogoUpload(event.target.files?.[0])}
                        />
                        <small>
                          {isUploadingEditLogo
                            ? t("admin.logoUploading")
                            : editLogoFileName || t("admin.logoFileHint")}
                        </small>
                      </label>
                      <label className="field-label">
                        {t("admin.address")}
                        <input value={editForm.address} onChange={(event) => updateEditField("address", event.target.value)} />
                      </label>
                      <label className="field-label admin-notes">
                        {t("admin.notes")}
                        <textarea value={editForm.notes} onChange={(event) => updateEditField("notes", event.target.value)} />
                      </label>
                    </div>

                    <div className="admin-theme-row">
                      {[
                        ["primary_color", "admin.primaryColor"],
                        ["secondary_color", "admin.secondaryColor"],
                        ["accent_color", "admin.accentColor"],
                      ].map(([field, labelKey]) => (
                        <label className="admin-color-field" key={field}>
                          <span>{t(labelKey)}</span>
                          <input type="color" value={editForm[field]} onChange={(event) => updateEditField(field, event.target.value)} />
                          <code>{editForm[field]}</code>
                        </label>
                      ))}
                    </div>
                  </form>
                )}
              </div>
            ) : (
              <div className="admin-company-modal-body">
                <div className="segmented-control admin-status-filter" role="tablist">
                  {["all", "approved", "paused", "removed"].map((status) => (
                    <button
                      className={accountStatusFilter === status ? "active" : ""}
                      key={status}
                      type="button"
                      onClick={() => setAccountStatusFilter(status)}
                    >
                      {t(`admin.status.${status}`)}
                    </button>
                  ))}
                </div>
                <div className="admin-user-list">
                  {visibleCompanyAccounts.map((account) => (
                    <article className="admin-user-card" key={account.id}>
                      <div>
                        <span>{t("admin.username")}</span>
                        <strong>{account.display_name || account.username || account.email}</strong>
                        <small>{account.email || "-"}</small>
                        <div className="admin-account-badges">
                          <em className={account.status === "approved" ? "status-pill" : "status-pill status-failed"}>
                            {t(`admin.status.${account.status}`)}
                          </em>
                          {account.org_role === "owner" && <em className="status-pill">{t("admin.account.owner")}</em>}
                          {account.email_verification_required && !account.email_verified_at && (
                            <em className="status-pill status-processing">{t("admin.status.unverified")}</em>
                          )}
                          {account.contact_consent !== null && account.contact_consent !== undefined && (
                            <em className="status-pill">
                              {t(account.contact_consent ? "admin.account.contactYes" : "admin.account.contactNo")}
                            </em>
                          )}
                        </div>
                        {!account.is_admin && (
                          <div className="inline-actions admin-account-actions">
                            {account.status === "approved" ? (
                              <>
                                <button
                                  className="ghost-action inline"
                                  disabled={processingAccountId === account.id}
                                  type="button"
                                  onClick={() => handleAccountAction(account, "pause")}
                                >
                                  {t("admin.account.pause")}
                                </button>
                                <button
                                  className="ghost-action inline"
                                  disabled={processingAccountId === account.id}
                                  type="button"
                                  onClick={() => handleAccountAction(account, "remove")}
                                >
                                  {t("admin.account.remove")}
                                </button>
                              </>
                            ) : (
                              <button
                                className="ghost-action inline"
                                disabled={processingAccountId === account.id}
                                type="button"
                                onClick={() => handleAccountAction(account, "restore")}
                              >
                                {t("admin.account.restore")}
                              </button>
                            )}
                            {account.status === "paused" && (
                              <button
                                className="ghost-action inline"
                                disabled={processingAccountId === account.id}
                                type="button"
                                onClick={() => handleAccountAction(account, "remove")}
                              >
                                {t("admin.account.remove")}
                              </button>
                            )}
                            {account.org_role !== "owner" && account.status === "approved" && (
                              <button
                                className="ghost-action inline"
                                disabled={processingAccountId === account.id}
                                type="button"
                                onClick={() => handleAccountAction(account, "owner")}
                              >
                                {t("admin.account.makeOwner")}
                              </button>
                            )}
                            {account.status === "removed" && (
                              <button
                                className="ghost-action inline danger"
                                disabled={processingAccountId === account.id}
                                type="button"
                                onClick={() => handleAccountAction(account, "erase")}
                              >
                                {t("admin.account.erase")}
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                      <input
                        minLength={8}
                        placeholder={t("admin.newPassword")}
                        type="password"
                        value={resetPasswords[account.id] || ""}
                        onChange={(event) => updateResetPassword(account.id, event.target.value)}
                      />
                      <button
                        className="secondary-action inline"
                        disabled={resettingAccountId === account.id}
                        type="button"
                        onClick={() => handleResetPassword(account.id)}
                      >
                        {resettingAccountId === account.id ? t("admin.saving") : t("admin.resetPassword")}
                      </button>
                    </article>
                  ))}
                </div>

                <form className="panel admin-add-user-panel" onSubmit={handleAddCompanyUser}>
                  <div className="file-panel-heading">
                    <div>
                      <span className="eyebrow">{t("admin.users")}</span>
                      <h3>{t("admin.addUser")}</h3>
                    </div>
                  </div>
                  <div className="admin-inline-form">
                    <label className="field-label">
                      {t("admin.accountUsername")}
                      <input value={userForm.username} onChange={(event) => updateUserField("username", event.target.value)} required />
                    </label>
                    <label className="field-label">
                      {t("admin.accountEmail")}
                      <input value={userForm.email} onChange={(event) => updateUserField("email", event.target.value)} />
                    </label>
                    <label className="field-label">
                      {t("admin.password")}
                      <input type="password" minLength={8} value={userForm.password} onChange={(event) => updateUserField("password", event.target.value)} required />
                    </label>
                  </div>
                  <div className="modal-actions inline-actions">
                    <button className="primary-action inline" disabled={isAddingUser} type="submit">
                      {isAddingUser ? t("admin.saving") : t("admin.addUser")}
                    </button>
                  </div>
                </form>
              </div>
            )}
          </div>
        </div>
      )}

      {activeAdminTab === "activity" && (
      <div className="panel admin-alert-panel">
        <div className="file-panel-heading">
          <div>
            <span className="eyebrow">{t("admin.activity.tab")}</span>
            <h2>{activityView === "engagement" ? t("admin.engagement.title") : t("admin.activity.title")}</h2>
          </div>
          <div className="file-panel-actions">
            <div className="segmented-control" role="tablist">
              {["engagement", "log"].map((view) => (
                <button
                  key={view}
                  className={activityView === view ? "active" : ""}
                  type="button"
                  onClick={() => setActivityView(view)}
                >
                  {t(`admin.activity.view.${view}`)}
                </button>
              ))}
            </div>
            <button
              className="secondary-action inline"
              type="button"
              onClick={() => (activityView === "engagement" ? loadEngagement() : loadActivity())}
            >
              <Icon name="refresh" />
              {(activityView === "engagement" ? engagementLoading : activityLoading)
                ? t("common.loading")
                : t("admin.refresh")}
            </button>
          </div>
        </div>

        {activityView === "engagement" && (
          <>
            <div className="file-filter-bar admin-alert-filters">
              <FilterSelect
                label={t("admin.engagement.period")}
                value={engagementDays}
                onChange={setEngagementDays}
                options={ENGAGEMENT_WINDOWS.map((days) => ({
                  value: days,
                  label: t("admin.engagement.lastDays", { count: days }),
                }))}
              />
              <FilterSelect
                label={t("admin.engagement.groupBy")}
                value={engagementGroup}
                onChange={setEngagementGroup}
                options={[
                  { value: "account", label: t("admin.engagement.byAccount") },
                  { value: "company", label: t("admin.engagement.byCompany") },
                ]}
              />
            </div>
            <div className="engagement-flag-filters" role="group" aria-label={t("admin.engagement.signals")}>
              {["all", "rising", "quiet", "isNew"].map((flag) => (
                <button
                  key={flag}
                  className={engagementFlagFilter === flag ? `engagement-chip flag-${flag} active` : `engagement-chip flag-${flag}`}
                  type="button"
                  onClick={() => setEngagementFlagFilter(flag)}
                >
                  {t(`admin.engagement.flag.${flag}`)}
                  <span>{engagementView.counts[flag]}</span>
                </button>
              ))}
            </div>
            <p className="muted engagement-hint">{t("admin.engagement.hint", { count: engagementDays })}</p>
            <div className="data-table-shell">
              <div className="table-scroll">
                <table className="data-table engagement-table">
                  <thead>
                    <tr>
                      {["name", "last_active_at", ...ENGAGEMENT_COLUMNS].map((key) => (
                        <th key={key} className={key === "name" || key === "last_active_at" ? "" : "number"}>
                          <button className="engagement-sort" type="button" onClick={() => sortEngagementBy(key)}>
                            {t(`admin.engagement.column.${key}`)}
                            {engagementSort.key === key && (engagementSort.dir === "asc" ? " ↑" : " ↓")}
                          </button>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {engagementView.rows.map((row) => (
                      <tr key={row.key} className="engagement-row" onClick={() => setEngagementDetail(row)}>
                        <td>
                          <div className="engagement-name">
                            <strong>{row.name}</strong>
                            <small>{row.subtitle}</small>
                            <span className="engagement-flags">
                              {row.flags.rising && <span className="engagement-flag flag-rising">{t("admin.engagement.flag.rising")}</span>}
                              {row.flags.quiet && <span className="engagement-flag flag-quiet">{t("admin.engagement.flag.quiet")}</span>}
                              {row.flags.isNew && <span className="engagement-flag flag-isNew">{t("admin.engagement.flag.isNew")}</span>}
                            </span>
                          </div>
                        </td>
                        <td title={formatDateTime(row.last_active_at, language)}>{formatLastActive(row.last_active_at, t)}</td>
                        {ENGAGEMENT_COLUMNS.map((key) => {
                          const current = row.current[key] || 0;
                          const previous = row.previous[key] || 0;
                          const trend = trendOf(current, previous);
                          return (
                            <td key={key} className="number" title={t("admin.engagement.previous", { count: previous })}>
                              {current}
                              {trend !== "flat" && (
                                <small className={`engagement-trend trend-${trend}`}>
                                  {TREND_ARROWS[trend]} {previous}
                                </small>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            {!engagementView.rows.length && !engagementLoading && <p className="muted">{t("admin.activity.empty")}</p>}
          </>
        )}

        {activityView === "log" && (
          <>
            <div className="file-filter-bar admin-alert-filters">
              <FilterSelect
                label={t("admin.activity.eventType")}
                value={activityTypeFilter}
                onChange={setActivityTypeFilter}
                options={[
                  { value: "all", label: t("admin.activity.allTypes") },
                  ...ACTIVITY_EVENT_TYPES.map((type) => ({ value: type, label: t(`admin.activity.${type}`) })),
                ]}
              />
            </div>
            <div className="admin-alert-list">
              {filteredActivity.map((entry) => (
                <article className="admin-alert-card" key={entry.id}>
                  <div className="admin-alert-main">
                    <span className={`status-pill status-${entry.event_type}`}>
                      {t(`admin.activity.${entry.event_type}`)}
                    </span>
                    <div>
                      <strong>{getActivityAccountName(entry)}</strong>
                      <small>
                        {entry.company_name || t("common.unknown")} - {formatDateTime(entry.created_at, language)}
                      </small>
                    </div>
                  </div>
                  <div className="admin-alert-analysis activity-detail">
                    <span title={entry.metadata?.original_name || undefined}>{describeActivity(entry, t)}</span>
                  </div>
                </article>
              ))}
            </div>
            {!filteredActivity.length && !activityLoading && <p className="muted">{t("admin.activity.empty")}</p>}
          </>
        )}
      </div>
      )}

      {engagementDetail && (
        <div className="modal-backdrop admin-company-backdrop" role="presentation">
          <div className="modal-card modal-wide admin-upload-modal engagement-modal" role="dialog" aria-modal="true">
            <div className="modal-header">
              <div>
                <span className="eyebrow">{t("admin.activity.tab")}</span>
                <h2>{engagementDetail.name}</h2>
              </div>
              <button className="secondary-action inline" type="button" onClick={() => setEngagementDetail(null)}>
                {t("common.close")}
              </button>
            </div>
            <div className="admin-upload-detail-grid">
              {engagementDetail.accounts ? (
                engagementDetail.accounts.map((account) => (
                  <div key={account.user_id}>
                    <span>{account.username || account.user_id}</span>
                    <strong>{account.email || "-"}</strong>
                  </div>
                ))
              ) : (
                <>
                  <div><span>{t("admin.companyName")}</span><strong>{engagementDetail.company_name || t("common.unknown")}</strong></div>
                  <div><span>{t("admin.accountEmail")}</span><strong>{engagementDetail.email || "-"}</strong></div>
                </>
              )}
              {engagementDetailCompany?.contact_name && (
                <div><span>{t("admin.contactName")}</span><strong>{engagementDetailCompany.contact_name}</strong></div>
              )}
              {engagementDetailCompany?.contact_email && (
                <div><span>{t("admin.contactEmail")}</span><strong>{engagementDetailCompany.contact_email}</strong></div>
              )}
              {engagementDetailCompany?.contact_phone && (
                <div><span>{t("admin.contactPhone")}</span><strong>{engagementDetailCompany.contact_phone}</strong></div>
              )}
              <div>
                <span>{t("admin.engagement.column.last_active_at")}</span>
                <strong>{formatLastActive(engagementDetail.last_active_at, t)}</strong>
              </div>
            </div>
            <h3>{t("admin.engagement.lastDays", { count: engagementDays })}</h3>
            <div className="engagement-counter-grid">
              {ENGAGEMENT_DETAIL_COUNTERS.map((key) => {
                const current = engagementDetail.current[key] || 0;
                const previous = engagementDetail.previous[key] || 0;
                return (
                  <div key={key}>
                    <strong>{current}</strong>
                    <span>{t(`admin.engagement.column.${key}`)}</span>
                    <small className={`engagement-trend trend-${trendOf(current, previous)}`}>
                      {t("admin.engagement.previous", { count: previous })}
                    </small>
                  </div>
                );
              })}
            </div>
            <h3>{t("admin.engagement.timeline")}</h3>
            {engagementTimelineLoading && <p className="muted">{t("common.loading")}</p>}
            {!engagementTimelineLoading && !engagementTimeline.length && <p className="muted">{t("admin.activity.empty")}</p>}
            <div className="engagement-timeline">
              {engagementTimelineDays.map((day) => (
                <section key={day.key}>
                  <h4>{day.label}</h4>
                  {day.entries.map((entry) => (
                    <div className="engagement-timeline-row" key={entry.id}>
                      <time>{new Date(entry.created_at).toLocaleTimeString(getLocale(language), { hour: "2-digit", minute: "2-digit" })}</time>
                      <span className={`status-pill status-${entry.event_type}`}>{t(`admin.activity.${entry.event_type}`)}</span>
                      <span>
                        {engagementDetail.accounts && <strong>{getActivityAccountName(entry)} </strong>}
                        {describeActivity(entry, t)}
                        {entry.metadata?.acting_admin_id && (
                          <small className="muted"> ({t("admin.engagement.byAdmin")})</small>
                        )}
                      </span>
                    </div>
                  ))}
                </section>
              ))}
            </div>
          </div>
        </div>
      )}

    </section>
  );
}


export default AdminPage;


// Where a sign-up that created its own organisation ends up: that new
// organisation, or an existing one. Similar names are offered first, since
// sign-up never shows the list and colleagues create duplicates.
function PendingOrganisationChoice({ account, organisations, value, onChange, t }) {
  const similarIds = new Set((account.similar_companies || []).map((company) => company.id));
  const others = organisations.filter((company) => !similarIds.has(company.id));
  const otherChosen = Boolean(value) && !similarIds.has(value);
  const name = `pending-target-${account.id}`;
  return (
    <fieldset className="admin-pending-choice">
      <legend>{t(similarIds.size ? "admin.pending.similar" : "admin.pending.where")}</legend>
      <label>
        <input type="radio" name={name} checked={!value} onChange={() => onChange("")} />
        {t("admin.pending.keepNew", { company: account.company_name })}
      </label>
      {(account.similar_companies || []).map((company) => (
        <label key={company.id}>
          <input type="radio" name={name} checked={value === company.id} onChange={() => onChange(company.id)} />
          {t("admin.pending.addTo", { company: company.name })}
        </label>
      ))}
      {others.length ? (
        <label>
          <input
            type="radio"
            name={name}
            checked={otherChosen}
            onChange={() => onChange(others[0].id)}
          />
          {t("admin.pending.addToOther")}
          <select
            aria-label={t("admin.pending.addToOther")}
            disabled={!otherChosen}
            value={otherChosen ? value : others[0].id}
            onChange={(event) => onChange(event.target.value)}
          >
            {others.map((company) => (
              <option key={company.id} value={company.id}>
                {company.name}
              </option>
            ))}
          </select>
        </label>
      ) : null}
    </fieldset>
  );
}
