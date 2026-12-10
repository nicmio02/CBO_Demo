import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  DEFAULT_LANGUAGE,
  LANGUAGE_STORAGE_KEY,
  createTranslator,
  normalizeLanguage,
  translateApiError,
} from "./i18n";
import {
  IS_DEMO_MODE,
  getAccountTheme,
  getAdminOverview,
  getDocumentFileBlob,
  listAdminUploadAlerts,
  listPendingAccounts,
  listDocuments,
  loginLocalAccount,
  pingSession,
  resendVerification,
  setApiAccessToken,
  setApiActingUserId,
} from "./api";
import {
  assetUrl,
  clearPreviewCache,
  documentPreviewCache,
  getDocumentCacheKey,
  hexToRgbString,
  isAdminSession,
  rememberPreviewUrl,
  removePreviewUrl,
} from "./utils";
import { Icon, LanguageSwitcher } from "./components";
// Development only: the backend treats unauthenticated requests as localadmin.
const allowLocalAuth = import.meta.env.VITE_ALLOW_LOCAL_AUTH === "1";
import UploadPage from "./UploadView";
import AnalysePage from "./AnalysisView";
import FilesPage from "./FilesView";
import AdminPage from "./AdminView";
import GuidePage from "./GuideView";
import RegisterPage, { AgreementChecks } from "./RegisterView";
import AccountPage from "./AccountView";
import { ForgotPasswordPage, ResetPasswordPage, VerifyEmailPage } from "./AccountRecoveryView";
import DemoBanner from "./DemoBanner";
import { getDemoRole, getDemoSession, resetDemoState, setDemoRole } from "./demo/demoApi";
import "./styles.css";

const cbcLogoUrl = assetUrl("assets/cbc_logo.png");

const NAV_ITEMS = [
  { id: "upload", labelKey: "nav.upload", icon: "upload" },
  { id: "files", labelKey: "nav.files", icon: "files" },
  { id: "analyse", labelKey: "nav.analyse", icon: "analyse" },
  { id: "guide", labelKey: "nav.guide", icon: "guide" },
];
const ADMIN_NAV_ITEM = { id: "admin", labelKey: "nav.admin", icon: "shield" };
const PROJECT_CREATE_OPTION = "__create_project__";

const LOCAL_SESSION_KEY = "cbc-local-session";
const ADMIN_INSTANCE_KEY = "cbc-admin-instance";
const PREVIEW_PRELOAD_LIMIT = 6;

function getSavedLanguage() {
  try {
    return normalizeLanguage(window.localStorage.getItem(LANGUAGE_STORAGE_KEY));
  } catch {
    return DEFAULT_LANGUAGE;
  }
}

function readLocalSession() {
  try {
    return JSON.parse(window.localStorage.getItem(LOCAL_SESSION_KEY) || "null");
  } catch {
    return null;
  }
}

function decodeJwtPayload(token) {
  try {
    const payload = token?.split(".")?.[1];
    if (!payload) {
      return null;
    }
    const normalized = payload.replace(/-/g, "+").replace(/_/g, "/");
    const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, "=");
    return JSON.parse(window.atob(padded));
  } catch {
    return null;
  }
}

function isLocalSessionUsable(session) {
  if (!session?.access_token || !session?.user) {
    return false;
  }
  const payload = decodeJwtPayload(session.access_token);
  const expiresAt = Number(payload?.exp || 0) * 1000;
  return Boolean(expiresAt && expiresAt > Date.now() + 30000);
}

function writeLocalSession(authResult) {
  try {
    window.localStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(authResult));
  } catch {
    // Session persistence is optional; the token is still active in memory.
  }
}

function clearLocalSession() {
  try {
    window.localStorage.removeItem(LOCAL_SESSION_KEY);
  } catch {
    // Ignore storage failures.
  }
  setApiAccessToken(null);
  setApiActingUserId(null);
}

function getSavedAdminInstanceId() {
  try {
    return window.localStorage.getItem(ADMIN_INSTANCE_KEY) || "admin";
  } catch {
    return "admin";
  }
}

function saveAdminInstanceId(instanceId) {
  try {
    window.localStorage.setItem(ADMIN_INSTANCE_KEY, instanceId || "admin");
  } catch {
    // The selector still works for the current session.
  }
}

function readRecentAnalyses() {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(RECENT_ANALYSES_KEY) || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeRecentAnalyses(items) {
  try {
    window.localStorage.setItem(RECENT_ANALYSES_KEY, JSON.stringify(items.slice(0, 8)));
  } catch {
    // Recent analysis history is helpful, not required.
  }
}

function applyTheme(theme = {}) {
  const root = document.documentElement;
  const accent = theme.primary_color || "#236b38";
  const accentDark = theme.secondary_color || "#174d2a";
  const accentBright = theme.accent_color || "#ffb13d";
  root.style.setProperty("--accent", accent);
  root.style.setProperty("--accent-dark", accentDark);
  root.style.setProperty("--accent-bright", accentBright);
  root.style.setProperty("--accent-rgb", hexToRgbString(accent));
  root.style.setProperty("--accent-dark-rgb", hexToRgbString(accentDark));
  root.style.setProperty("--accent-bright-rgb", hexToRgbString(accentBright));
}

function getDefaultBrandTheme(user = null) {
  return {
    company_name: user?.app_metadata?.company_name || "CBC",
    logo_url: "",
    primary_color: "#236b38",
    secondary_color: "#174d2a",
    accent_color: "#ffb13d",
  };
}

function App() {
  const workspaceRef = useRef(null);
  const [activePage, setActivePage] = useState(IS_DEMO_MODE ? "analyse" : "upload");
  const [demoRole, setDemoRoleState] = useState(() => (IS_DEMO_MODE ? getDemoRole() : "user"));
  const [collapsed, setCollapsed] = useState(false);
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false);
  const [analysisRefreshKey, setAnalysisRefreshKey] = useState(0);
  const [analysisDocumentId, setAnalysisDocumentId] = useState(IS_DEMO_MODE ? "doc-nh-wbo" : "");
  const [session, setSession] = useState(null);
  const [brandTheme, setBrandTheme] = useState(getDefaultBrandTheme);
  const [themeRefreshKey, setThemeRefreshKey] = useState(0);
  const [adminInstances, setAdminInstances] = useState([]);
  const [adminUnreadUploads, setAdminUnreadUploads] = useState(0);
  const [adminPendingAccounts, setAdminPendingAccounts] = useState(0);
  const [selectedAdminInstanceId, setSelectedAdminInstanceId] = useState(getSavedAdminInstanceId);
  const [authLoading, setAuthLoading] = useState(true);
  const [language, setLanguage] = useState(getSavedLanguage);
  const [documentArchiveCache, setDocumentArchiveCache] = useState({
    cacheKey: "",
    documents: [],
    loadedAt: 0,
    isLoading: false,
    error: "",
  });
  const t = useMemo(() => createTranslator(language), [language]);
  const availableNavItems = useMemo(
    () => (isAdminSession(session?.user) ? [...NAV_ITEMS, ADMIN_NAV_ITEM] : NAV_ITEMS),
    [session?.user],
  );
  const activeNavItem = availableNavItems.find((item) => item.id === activePage) || NAV_ITEMS[0];
  const mobilePageTitle = activePage === "account" ? t("account.title") : t(activeNavItem.labelKey);

  function scrollWorkspaceToTop(behavior = "smooth") {
    window.requestAnimationFrame(() => {
      workspaceRef.current?.scrollTo({ top: 0, left: 0, behavior });
      window.scrollTo({ top: 0, left: 0, behavior });
    });
  }

  useEffect(() => {
    document.documentElement.lang = language;
    try {
      window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
    } catch {
      // Local storage can be unavailable in privacy-restricted browsers.
    }
  }, [language]);

  useEffect(() => {
    if (!isMobileNavOpen) {
      return undefined;
    }

    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, [isMobileNavOpen]);

  useEffect(() => {
    if (!session?.user || !isAdminSession(session.user)) {
      setAdminUnreadUploads(0);
      setAdminPendingAccounts(0);
      return undefined;
    }

    function loadUnreadUploads() {
      if (document.hidden) {
        return;
      }
      listAdminUploadAlerts()
        .then((alerts) => {
          setAdminUnreadUploads((alerts || []).filter((alert) => !alert.is_read).length);
        })
        .catch(() => {
          // The badge is helpful, but it should never interrupt normal navigation.
        });
      listPendingAccounts()
        .then((accounts) => setAdminPendingAccounts((accounts || []).length))
        .catch(() => {});
    }

    loadUnreadUploads();
    const timer = window.setInterval(loadUnreadUploads, 60000);
    return () => window.clearInterval(timer);
  }, [session]);


  function handleDemoRoleSwitch(nextRole) {
    const nextSession = setDemoRole(nextRole);
    setDemoRoleState(nextRole);
    setSession(nextSession);
    setSelectedAdminInstanceId("admin");
    setDocumentArchiveCache({
      cacheKey: "",
      documents: [],
      loadedAt: 0,
      isLoading: false,
      error: "",
    });
    clearPreviewCache();
    setThemeRefreshKey((value) => value + 1);
    setAnalysisRefreshKey((value) => value + 1);
    if (nextRole === "admin") {
      setActivePage("admin");
    } else if (activePage === "admin") {
      setActivePage("analyse");
    }
  }

  function handleDemoReset() {
    resetDemoState();
    setDocumentArchiveCache({
      cacheKey: "",
      documents: [],
      loadedAt: 0,
      isLoading: false,
      error: "",
    });
    clearPreviewCache();
    setAnalysisDocumentId("doc-nh-wbo");
    setThemeRefreshKey((value) => value + 1);
    setAnalysisRefreshKey((value) => value + 1);
  }

  function handleLanguageChange(nextLanguage) {
    setLanguage(normalizeLanguage(nextLanguage));
    setIsMobileNavOpen(false);
  }

  function handleAdminInstanceChange(instanceId) {
    const nextId = instanceId || "admin";
    saveAdminInstanceId(nextId);
    setSelectedAdminInstanceId(nextId);
    setDocumentArchiveCache({
      cacheKey: "",
      documents: [],
      loadedAt: 0,
      isLoading: false,
      error: "",
    });
    clearPreviewCache();
    setAnalysisRefreshKey((value) => value + 1);
  }

  function handleAdminOverviewLoaded(overview) {
    const instances = (overview.companies || []).map((company) => {
      const account = (overview.accounts || []).find((item) => item.company_id === company.id);
      return {
        ...company,
        account_id: account?.id || "",
      };
    });
    setAdminInstances(instances);
    setSelectedAdminInstanceId((current) => {
      const saved = current || getSavedAdminInstanceId();
      const next = saved === "admin" || instances.some((item) => item.id === saved)
        ? saved
        : "admin";
      saveAdminInstanceId(next);
      return next;
    });
  }

  useEffect(() => {
    let cancelled = false;

    async function loadInitialSession() {
      if (IS_DEMO_MODE) {
        if (!cancelled) {
          setSession(getDemoSession(getDemoRole()));
          setAuthLoading(false);
        }
        return;
      }
      const savedLocalSession = readLocalSession();
      if (isLocalSessionUsable(savedLocalSession)) {
        if (!cancelled) {
          setSession({ user: savedLocalSession.user, isLocalAccount: true });
          setApiAccessToken(savedLocalSession.access_token);
          setAuthLoading(false);
        }
        return;
      }

      if (savedLocalSession) {
        clearLocalSession();
      }

      if (allowLocalAuth && !cancelled) {
        setSession({ user: { id: "localadmin", email: "localadmin" } });
        setApiAccessToken(null);
      }
      if (!cancelled) {
        setAuthLoading(false);
      }
    }

    loadInitialSession().catch(() => {
      clearLocalSession();
      if (!cancelled) {
        setSession(null);
        setApiAccessToken(null);
        setAuthLoading(false);
      }
    });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!session?.user) {
      applyTheme();
      setBrandTheme(getDefaultBrandTheme());
      setAdminInstances([]);
      setApiActingUserId(null);
      return undefined;
    }

    if (isAdminSession(session.user)) {
      return undefined;
    }

    setBrandTheme(getDefaultBrandTheme(session.user));
    setApiActingUserId(null);
    let cancelled = false;
    getAccountTheme()
      .then((theme) => {
        if (!cancelled) {
          applyTheme(theme);
          setBrandTheme({
            company_name: theme.company_name || session.user?.app_metadata?.company_name || "CBC",
            logo_url: theme.logo_url || "",
            primary_color: theme.primary_color,
            secondary_color: theme.secondary_color,
            accent_color: theme.accent_color,
          });
        }
      })
      .catch(() => {
        if (!cancelled) {
          applyTheme();
          setBrandTheme(getDefaultBrandTheme(session.user));
        }
      });

    return () => {
      cancelled = true;
    };
  }, [session?.user?.id, themeRefreshKey]);

  useEffect(() => {
    if (!session?.user) {
      return undefined;
    }
    pingSession().catch(() => {
      // Activity logging is best-effort; ignore failures.
    });
  }, [session?.user?.id]);

  useEffect(() => {
    if (!session?.user || !isAdminSession(session.user)) {
      return undefined;
    }

    let cancelled = false;
    getAdminOverview()
      .then((overview) => {
        if (cancelled) {
          return;
        }
        handleAdminOverviewLoaded(overview);
      })
      .catch(() => {
        if (!cancelled) {
          setAdminInstances([]);
          setSelectedAdminInstanceId("admin");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [session?.user?.id]);

  useEffect(() => {
    if (!session?.user || !isAdminSession(session.user)) {
      return;
    }

    const selectedInstance = adminInstances.find((instance) => instance.id === selectedAdminInstanceId);
    if (!selectedInstance) {
      const defaultTheme = getDefaultBrandTheme(session.user);
      setApiActingUserId(null);
      applyTheme(defaultTheme);
      setBrandTheme(defaultTheme);
      return;
    }

    setApiActingUserId(selectedInstance.account_id || null);
    applyTheme(selectedInstance);
    setBrandTheme({
      company_name: selectedInstance.name,
      logo_url: selectedInstance.logo_url || "",
      primary_color: selectedInstance.primary_color,
      secondary_color: selectedInstance.secondary_color,
      accent_color: selectedInstance.accent_color,
    });
  }, [adminInstances, selectedAdminInstanceId, session?.user?.id]);

  useEffect(() => {
    if (!session?.user) {
      setDocumentArchiveCache({
        cacheKey: "",
        documents: [],
        loadedAt: 0,
        isLoading: false,
        error: "",
      });
      clearPreviewCache();
      return undefined;
    }

    const cacheKey = getDocumentCacheKey(session.user);
    let cancelled = false;
    setDocumentArchiveCache((current) => ({
      cacheKey,
      documents: current.cacheKey === cacheKey ? current.documents : [],
      loadedAt: current.cacheKey === cacheKey ? current.loadedAt : 0,
      isLoading: true,
      error: "",
    }));

    listDocuments()
      .then((documents) => {
        if (!cancelled) {
          setDocumentArchiveCache({
            cacheKey,
            documents,
            loadedAt: Date.now(),
            isLoading: false,
            error: "",
          });
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setDocumentArchiveCache((current) => ({
            ...current,
            cacheKey,
            isLoading: false,
            error: err.message,
          }));
        }
      });

    return () => {
      cancelled = true;
    };
  }, [session?.user?.id]);

  useEffect(() => {
    if (!session?.user || !documentArchiveCache.documents.length) {
      return undefined;
    }

    let cancelled = false;
    const preloadTimer = window.setTimeout(async () => {
      const preloadDocuments = documentArchiveCache.documents.slice(0, PREVIEW_PRELOAD_LIMIT);
      for (const documentItem of preloadDocuments) {
        if (cancelled) {
          break;
        }
        // A hand-entered (template) document is a workbook with no preview.
        if (documentPreviewCache.has(documentItem.id) || documentItem.source_type === "template") {
          continue;
        }
        try {
          const blob = await getDocumentFileBlob(documentItem.id);
          if (cancelled) {
            break;
          }
          rememberPreviewUrl(documentItem.id, URL.createObjectURL(blob));
        } catch {
          // Preview warmup is best-effort; the card can still show its fallback state.
        }
      }
    }, 600);

    return () => {
      cancelled = true;
      window.clearTimeout(preloadTimer);
    };
  }, [documentArchiveCache.cacheKey, documentArchiveCache.loadedAt, session?.user?.id]);

  function handleNavigate(page) {
    const isCurrentPage = page === activePage;
    if (page === "analyse") {
      setAnalysisDocumentId("");
    }
    setActivePage(page);
    setIsMobileNavOpen(false);
    scrollWorkspaceToTop(isCurrentPage ? "smooth" : "auto");
    if (page === "analyse") {
      setAnalysisRefreshKey((value) => value + 1);
    }
  }

  function handleGoAnalyse(documentId = "") {
    setAnalysisDocumentId(documentId || "");
    setActivePage("analyse");
    scrollWorkspaceToTop("auto");
    setAnalysisRefreshKey((value) => value + 1);
  }

  async function handleSignOut() {
    setIsMobileNavOpen(false);
    clearLocalSession();
    setSession(null);
    setDocumentArchiveCache({
      cacheKey: "",
      documents: [],
      loadedAt: 0,
      isLoading: false,
      error: "",
    });
    clearPreviewCache();
    setActivePage("upload");
    setAnalysisRefreshKey((value) => value + 1);
  }

  function handleLocalLogin(authResult) {
    writeLocalSession(authResult);
    setApiAccessToken(authResult.access_token);
    setSession({ user: authResult.user, isLocalAccount: true });
  }

  function handleDocumentsLoaded(documents) {
    if (!session?.user) {
      return;
    }
    setDocumentArchiveCache({
      cacheKey: getDocumentCacheKey(session.user),
      documents,
      loadedAt: Date.now(),
      isLoading: false,
      error: "",
    });
  }

  function handleDocumentRemoved(documentId) {
    removePreviewUrl(documentId);
    setDocumentArchiveCache((current) => ({
      ...current,
      documents: current.documents.filter((document) => document.id !== documentId),
      loadedAt: Date.now(),
    }));
  }

  // Pages reached without a session: sign-up, invite links and the links in emails.
  const path = window.location.pathname;
  const publicPageProps = { language, onLanguageChange: handleLanguageChange, t };
  if (path === "/addnewaccount" || path === "/register") {
    return <RegisterPage {...publicPageProps} />;
  }
  if (path.startsWith("/invite/")) {
    const inviteToken = decodeURIComponent(path.slice("/invite/".length));
    return <RegisterPage {...publicPageProps} inviteToken={inviteToken} />;
  }
  if (path === "/verify-email") {
    return <VerifyEmailPage {...publicPageProps} />;
  }
  if (path === "/forgot-password") {
    return <ForgotPasswordPage {...publicPageProps} />;
  }
  if (path === "/reset-password") {
    return <ResetPasswordPage {...publicPageProps} />;
  }

  if (authLoading) {
    return (
      <main className="auth-page">
        <section className="auth-card">
          <img className="auth-logo" src={cbcLogoUrl} alt="CBC logo" />
          <span className="eyebrow">CBC</span>
          <h1>{t("auth.loadingTitle")}</h1>
          <p className="muted">{t("auth.loadingBody")}</p>
          <LanguageSwitcher language={language} onLanguageChange={handleLanguageChange} t={t} />
        </section>
      </main>
    );
  }

  if (!session) {
    return (
      <AuthPage
        language={language}
        onLanguageChange={handleLanguageChange}
        onLocalLogin={handleLocalLogin}
        t={t}
      />
    );
  }

  return (
    <div className={IS_DEMO_MODE ? "demo-shell-wrap" : ""}>
      {IS_DEMO_MODE && (
        <DemoBanner
          role={demoRole}
          onSwitchRole={handleDemoRoleSwitch}
          onReset={handleDemoReset}
          t={t}
        />
      )}
    <div className={`app-shell ${collapsed ? "is-collapsed" : ""} ${isMobileNavOpen ? "is-mobile-nav-open" : ""}`}>
      <header className="mobile-topbar">
        <div className="mobile-topbar-brand">
          <img src={brandTheme?.logo_url || cbcLogoUrl} alt="" />
          <div>
            <strong>{brandTheme?.company_name || session.user?.app_metadata?.company_name || "CBC"}</strong>
            <span>{mobilePageTitle}</span>
          </div>
        </div>
        <button
          aria-expanded={isMobileNavOpen}
          aria-label={isMobileNavOpen ? t("common.close") : t("nav.label")}
          className="mobile-menu-button"
          type="button"
          onClick={() => setIsMobileNavOpen((value) => !value)}
        >
          <Icon name={isMobileNavOpen ? "collapse" : "menu"} />
        </button>
      </header>
      <button
        aria-label={t("common.close")}
        className="mobile-nav-backdrop"
        type="button"
        onClick={() => setIsMobileNavOpen(false)}
      />
      <Sidebar
        activePage={activePage}
        adminInstances={adminInstances}
        adminUnreadUploads={adminUnreadUploads}
        adminPendingAccounts={adminPendingAccounts}
        collapsed={collapsed}
        brandTheme={brandTheme}
        isMobileOpen={isMobileNavOpen}
        language={language}
        selectedAdminInstanceId={selectedAdminInstanceId}
        t={t}
        user={session.user}
        onAdminInstanceChange={handleAdminInstanceChange}
        onLanguageChange={handleLanguageChange}
        onNavigate={handleNavigate}
        onSignOut={handleSignOut}
        onToggle={() => setCollapsed((value) => !value)}
      />
      <main className="workspace" ref={workspaceRef}>
        <ViewErrorBoundary resetKey={activePage} t={t}>
          {activePage === "upload" && (
            <UploadPage language={language} onGoAnalyse={handleGoAnalyse} onGoFiles={() => handleNavigate("files")} t={t} />
          )}
          {activePage === "analyse" && (
            <AnalysePage
              initialDocumentId={analysisDocumentId}
              language={language}
              refreshKey={analysisRefreshKey}
              t={t}
            />
          )}
          {activePage === "files" && (
            <FilesPage
              documentCache={documentArchiveCache}
              language={language}
              t={t}
              user={session.user}
              onDocumentRemoved={handleDocumentRemoved}
              onDocumentsLoaded={handleDocumentsLoaded}
            />
          )}
          {activePage === "admin" && (
            <AdminPage
              language={language}
              t={t}
              onAdminOverviewLoaded={handleAdminOverviewLoaded}
              onDocumentsLoaded={handleDocumentsLoaded}
              onUploadUnreadCountChange={setAdminUnreadUploads}
            />
          )}
          {activePage === "guide" && (
            <GuidePage language={language} t={t} />
          )}
          {activePage === "account" && (
            <AccountPage
              language={language}
              t={t}
              user={session.user}
              onOrganisationChanged={() => setThemeRefreshKey((value) => value + 1)}
            />
          )}
        </ViewErrorBoundary>
      </main>
    </div>
    </div>
  );
}

// Without this, one unexpected API shape takes the whole app to a white screen
// instead of one broken panel. `resetKey` is the active page, so navigating away
// clears the error rather than trapping the user on the fallback.
class ViewErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidUpdate(previousProps) {
    if (this.state.hasError && previousProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false });
    }
  }

  componentDidCatch(error, info) {
    console.error("View crashed", error, info);
  }

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }
    const { t } = this.props;
    return (
      <div className="page-grid">
        <section className="panel view-error-panel">
          <h2>{t("error.viewTitle")}</h2>
          <p>{t("error.viewBody")}</p>
          <button
            className="primary-action inline"
            type="button"
            onClick={() => this.setState({ hasError: false })}
          >
            {t("error.viewRetry")}
          </button>
        </section>
      </div>
    );
  }
}

function Sidebar({
  activePage,
  adminInstances,
  adminUnreadUploads,
  adminPendingAccounts,
  brandTheme,
  collapsed,
  isMobileOpen,
  language,
  selectedAdminInstanceId,
  t,
  user,
  onAdminInstanceChange,
  onLanguageChange,
  onNavigate,
  onSignOut,
  onToggle,
}) {
  const [instanceMenuOpen, setInstanceMenuOpen] = useState(false);
  const displayName = user?.user_metadata?.full_name || user?.email || t("common.user");
  const brandName = brandTheme?.company_name || user?.app_metadata?.company_name || "CBC";
  const logoUrl = brandTheme?.logo_url || cbcLogoUrl;
  const isCollapsed = collapsed && !isMobileOpen;
  const canSwitchInstances = isAdminSession(user) && !isCollapsed;
  const instanceOptions = [
    {
      id: "admin",
      name: "CBC Workspace",
      logo_url: cbcLogoUrl,
    },
    ...adminInstances.map((instance) => ({
      id: instance.id,
      name: instance.name,
      logo_url: instance.logo_url || cbcLogoUrl,
    })),
  ];
  const navItems = isAdminSession(user) ? [...NAV_ITEMS, ADMIN_NAV_ITEM] : NAV_ITEMS;

  function selectInstance(instanceId) {
    onAdminInstanceChange(instanceId);
    setInstanceMenuOpen(false);
  }

  return (
    <aside className={isMobileOpen ? "sidebar mobile-open" : "sidebar"}>
      <div className="brand-row">
        <img className="logo-mark" src={logoUrl} alt={`${brandName} logo`} />
        <button
          aria-label={isCollapsed ? t("nav.expand") : t("nav.collapse")}
          className="menu-button sidebar-toggle"
          type="button"
          onClick={onToggle}
        >
          <Icon name={isCollapsed ? "expand" : "collapse"} />
        </button>
      </div>
      {!isCollapsed && <strong className="brand-lettering">{brandName}</strong>}
      {canSwitchInstances && (
        <div className="instance-switcher">
          <span>{t("admin.instance")}</span>
          <button
            aria-expanded={instanceMenuOpen}
            className="instance-select-button"
            type="button"
            onClick={() => setInstanceMenuOpen((value) => !value)}
          >
            <img src={logoUrl} alt="" />
            <strong>{brandName}</strong>
          </button>
          {instanceMenuOpen && (
            <div className="instance-menu" role="listbox" aria-label={t("admin.instance")}>
              {instanceOptions.map((instance) => (
                <button
                  className={selectedAdminInstanceId === instance.id ? "active" : ""}
                  key={instance.id}
                  type="button"
                  onClick={() => selectInstance(instance.id)}
                >
                  <img src={instance.logo_url} alt="" />
                  <span>{instance.name}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
      {!isCollapsed && <p className="nav-label">{t("nav.label")}</p>}
      <nav className="nav-list">
        {navItems.map((item) => (
          <button
            className={activePage === item.id ? "nav-item active" : "nav-item"}
            key={item.id}
            type="button"
            onClick={() => onNavigate(item.id)}
          >
            <span className="nav-icon">
              <Icon name={item.icon} />
            </span>
            {!isCollapsed && <span>{t(item.labelKey)}</span>}
            {item.id === "admin" && adminPendingAccounts > 0 && (
              <span className="nav-upload-badge nav-pending-badge" title={t("admin.pending.badge", { count: adminPendingAccounts })}>
                {adminPendingAccounts}
              </span>
            )}
            {item.id === "admin" && adminUnreadUploads > 0 && (
              <span className="nav-upload-badge" title={`${adminUnreadUploads} unread uploads`}>
                {adminUnreadUploads > 99 ? "99+" : adminUnreadUploads}
              </span>
            )}
          </button>
        ))}
      </nav>
      <LanguageSwitcher
        compact={isCollapsed}
        language={language}
        onLanguageChange={onLanguageChange}
        t={t}
      />
      {!isCollapsed && (
        <div className="user-card">
          <span>{t("common.user")}</span>
          <strong>{displayName}</strong>
          <small>{user?.email || user?.id}</small>
          {user?.id !== "localadmin" && (
            <button className="ghost-action user-signout" type="button" onClick={() => onNavigate("account")}>
              {t("account.open")}
            </button>
          )}
          <button className="ghost-action user-signout" type="button" onClick={onSignOut}>
            {t("common.signOut")}
          </button>
        </div>
      )}
    </aside>
  );
}

function AuthPage({ language, onLanguageChange, onLocalLogin, t }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isUnverified, setIsUnverified] = useState(false);
  const [notice, setNotice] = useState("");
  const [isBusy, setIsBusy] = useState(false);
  // Shown once login answers that the current data agreement isn't accepted yet.
  const [needsAgreement, setNeedsAgreement] = useState(false);
  const [acceptData, setAcceptData] = useState(false);
  const [acceptContact, setAcceptContact] = useState(false);

  async function handleResendVerification() {
    setNotice("");
    try {
      await resendVerification(email);
      setNotice(t("auth.resendDone"));
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setIsUnverified(false);
    setNotice("");
    if (needsAgreement && !acceptData) {
      setError(t("agreements.required"));
      return;
    }

    setIsBusy(true);
    try {
      const authResult = await loginLocalAccount(
        needsAgreement
          ? { email, password, acceptDataAgreement: acceptData, acceptContact }
          : { email, password },
      );
      onLocalLogin(authResult);
    } catch (err) {
      const message = translateApiError(err.message, language, t);
      if (message === t("agreements.required")) {
        setNeedsAgreement(true);
      } else {
        setError(message);
      }
      setIsUnverified(message === t("api.emailNotVerified"));
    } finally {
      setIsBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-detail" aria-hidden="true">
          <span>{t("auth.brandSubtitle")}</span>
        </div>
        <img className="auth-logo" src={cbcLogoUrl} alt="CBC logo" />
        <div className="auth-heading">
          <h1>{t("auth.brandTitle")}</h1>
          <p>{t("auth.brandSubtitle")}</p>
          <h2>{t("auth.loginTitle")}</h2>
        </div>
        <LanguageSwitcher language={language} onLanguageChange={onLanguageChange} t={t} />
        <form className="auth-form" onSubmit={handleSubmit}>
          <label className="field-label">
            {t("auth.email")}
            <input
              autoComplete="username"
              type="text"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>
          <label className="field-label">
            {t("auth.password")}
            <input
              autoComplete="current-password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </label>
          {needsAgreement && <p className="field-hint">{t("agreements.loginPrompt")}</p>}
          {needsAgreement && (
            <AgreementChecks
              acceptContact={acceptContact}
              acceptData={acceptData}
              t={t}
              onAcceptContact={setAcceptContact}
              onAcceptData={setAcceptData}
            />
          )}
          <button className="primary-action" disabled={isBusy} type="submit">
            {isBusy ? t("auth.busy") : t(needsAgreement ? "agreements.continue" : "auth.submit")}
          </button>
        </form>
        {error && <p className="error-text">{error}</p>}
        {isUnverified && (
          <button className="ghost-action inline" type="button" onClick={handleResendVerification}>
            {t("auth.resendVerification")}
          </button>
        )}
        {notice && <p className="success-text">{notice}</p>}
        <p className="auth-secondary-action">
          <a href="/forgot-password">{t("auth.forgotLink")}</a>
        </p>
        <p className="auth-secondary-action">
          {t("auth.noAccount")} <a href="/addnewaccount">{t("auth.registerLink")}</a>
        </p>
      </section>
    </main>
  );
}


createRoot(document.getElementById("root")).render(<App />);
