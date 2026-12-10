import { DEFAULT_LANGUAGE, getLocale } from "./i18n";

export const PREVIEW_CACHE_LIMIT = 12;

export const UI_TEXT_LIMITS = {
  chip: 26,
  cardTitle: 42,
  chartLabel: 24,
  modalTitle: 52,
  table: 36,
  tableHeader: 28,
};

export const documentPreviewCache = new Map();

export function isPdfFile(candidate) {
  return (
    candidate?.type === "application/pdf" ||
    candidate?.name?.toLowerCase().endsWith(".pdf")
  );
}

export function formatByteSize(bytes, language, t) {
  if (!bytes) {
    return t("upload.fileSizeUnknown");
  }

  const units = ["B", "KB", "MB", "GB"];
  let size = bytes;
  let unitIndex = 0;

  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex += 1;
  }

  return `${new Intl.NumberFormat(getLocale(language), {
    maximumFractionDigits: unitIndex === 0 ? 0 : 1,
  }).format(size)} ${units[unitIndex]}`;
}

export function formatFileSize(candidate, language, t) {
  return formatByteSize(candidate?.size, language, t);
}

export function formatDateTime(value, language) {
  if (!value) {
    return "-";
  }

  return new Intl.DateTimeFormat(getLocale(language), {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

export function formatDurationMs(value, language = DEFAULT_LANGUAGE) {
  const ms = Number(value);
  if (!Number.isFinite(ms) || ms < 0) {
    return "-";
  }
  if (ms < 1000) {
    return `${Math.round(ms)} ms`;
  }
  if (ms < 60000) {
    return `${new Intl.NumberFormat(getLocale(language), { maximumFractionDigits: 1 }).format(ms / 1000)} s`;
  }
  const minutes = Math.floor(ms / 60000);
  const seconds = Math.round((ms % 60000) / 1000);
  return `${minutes}m ${seconds}s`;
}

export function formatOwnerLabel(owner = "") {
  if (owner && typeof owner === "object") {
    const companyName = String(owner.owner_company_name || "").trim();
    const username = String(owner.owner_username || "").trim();
    const userId = String(owner.user_id || "").trim();
    if (companyName && username) {
      return `${companyName} - ${username}`;
    }
    if (companyName) {
      return companyName;
    }
    if (username) {
      return username;
    }
    owner = userId;
  }

  const value = String(owner || "").trim();
  if (!value) {
    return "-";
  }
  if (value.includes("@")) {
    return value;
  }
  return value.length > 12 ? `${value.slice(0, 8)}...${value.slice(-4)}` : value;
}

// Canonical parameter names are database join keys and must never change, but
// they spell microns in ASCII ("Zand 63-2000um"). Prettify for display only, and
// only after a digit: Aluminium, Ammonium, Calcium, Kalium, Lutum, Magnesium and
// Natrium all legitimately end in "um".
export function formatParameterName(value) {
  return String(value ?? "").replace(/(\d)\s*um\b/g, "$1\u00b5m");
}

export function formatValue(value, language = DEFAULT_LANGUAGE) {
  if (value == null || value === "") {
    return "-";
  }
  const numeric = Number(value);
  if (Number.isFinite(numeric)) {
    return Math.abs(numeric) >= 100
      ? numeric.toLocaleString(getLocale(language), { maximumFractionDigits: 0 })
      : numeric.toLocaleString(getLocale(language), { maximumFractionDigits: 2 });
  }
  return String(value);
}

// Lab report titles carry their identifying detail up front ("Eurofins rapport
// 2026-0412 ..."), so trimming the middle hid the one part that tells two reports
// apart. Titles trim from the end; chips, chart labels and table cells keep
// truncateMiddle, where the tail is often the distinguishing half.
export function truncateEnd(value, maxLength = UI_TEXT_LIMITS.cardTitle) {
  const text = String(value ?? "").trim();
  if (!text || text.length <= maxLength) {
    return text;
  }
  if (maxLength <= 3) {
    return text.slice(0, maxLength);
  }
  return `${text.slice(0, maxLength - 3).trimEnd()}...`;
}

export function truncateMiddle(value, maxLength = UI_TEXT_LIMITS.cardTitle) {
  const text = String(value ?? "").trim();
  if (!text || text.length <= maxLength) {
    return text;
  }
  if (maxLength <= 3) {
    return text.slice(0, maxLength);
  }

  const marker = "...";
  const available = maxLength - marker.length;
  const startLength = Math.ceil(available * 0.58);
  const endLength = Math.floor(available * 0.42);
  return `${text.slice(0, startLength)}${marker}${text.slice(Math.max(startLength, text.length - endLength))}`;
}

export function isAdminSession(user) {
  const metadata = user?.app_metadata || {};
  const role = String(metadata.role || "").toLowerCase();
  const roles = Array.isArray(metadata.roles)
    ? metadata.roles.map((item) => String(item).toLowerCase())
    : [];
  const userId = String(user?.id || "").toLowerCase();
  return (
    metadata.is_admin === true ||
    role === "admin" ||
    roles.includes("admin") ||
    userId === "localadmin"
  );
}

export function getDocumentCacheKey(user) {
  return `${user?.id || "anonymous"}:${isAdminSession(user) ? "admin" : "user"}`;
}

export function rememberPreviewUrl(documentId, url) {
  if (documentPreviewCache.has(documentId)) {
    const cached = documentPreviewCache.get(documentId);
    documentPreviewCache.delete(documentId);
    documentPreviewCache.set(documentId, cached);
    return;
  }

  documentPreviewCache.set(documentId, url);
  while (documentPreviewCache.size > PREVIEW_CACHE_LIMIT) {
    const [oldestId, oldestUrl] = documentPreviewCache.entries().next().value;
    documentPreviewCache.delete(oldestId);
    URL.revokeObjectURL(oldestUrl);
  }
}

export function removePreviewUrl(documentId) {
  const cached = documentPreviewCache.get(documentId);
  if (cached) {
    URL.revokeObjectURL(cached);
    documentPreviewCache.delete(documentId);
  }
}

export function clearPreviewCache() {
  documentPreviewCache.forEach((url) => URL.revokeObjectURL(url));
  documentPreviewCache.clear();
}

export function formatSampleCount(count, language) {
  if (language === "en") {
    return `${count} ${count === 1 ? "sample" : "samples"}`;
  }

  return `${count} ${count === 1 ? "monster" : "monsters"}`;
}

export function formatSourceReportCount(count, language) {
  if (language === "en") {
    return `${count} ${count === 1 ? "source report" : "source reports"}`;
  }

  return `${count} ${count === 1 ? "bronrapport" : "bronrapporten"}`;
}

export function formatDocumentCount(count, language) {
  if (language === "en") {
    return `${count} ${count === 1 ? "document" : "documents"}`;
  }

  return `${count} ${count === 1 ? "document" : "documenten"}`;
}

export function getSampleBadge(name = "") {
  const sampleCode = String(name).match(/\(([^)]+)\)\s*$/);
  if (sampleCode?.[1]) {
    return sampleCode[1].slice(0, 4).toUpperCase();
  }

  return String(name)
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase() || "S";
}

export function formatStatus(status, t) {
  const key = `status.${status}`;
  const translated = t(key);
  return translated === key ? status : translated;
}

const RECENT_ANALYSES_KEY = "cbc-recent-analyses";

export function readRecentAnalyses() {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(RECENT_ANALYSES_KEY) || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function writeRecentAnalyses(items) {
  try {
    window.localStorage.setItem(RECENT_ANALYSES_KEY, JSON.stringify(items.slice(0, 8)));
  } catch {
    // Recent analysis history is helpful, not required.
  }
}

export function hexToRgbString(hex) {
  const trimmed = String(hex || "").replace("#", "").trim();
  if (trimmed.length !== 6) {
    return "35 107 56";
  }
  const r = parseInt(trimmed.slice(0, 2), 16);
  const g = parseInt(trimmed.slice(2, 4), 16);
  const b = parseInt(trimmed.slice(4, 6), 16);
  return `${r} ${g} ${b}`;
}

export function readThemeColor(variableName, fallback) {
  if (typeof window === "undefined") {
    return fallback;
  }
  const value = window.getComputedStyle(document.documentElement).getPropertyValue(variableName).trim();
  return value || fallback;
}

export function mixHex(colorA, colorB, ratio = 0.5) {
  const parse = (value) => {
    const trimmed = String(value || "").replace("#", "").trim();
    if (trimmed.length !== 6) {
      return [0, 0, 0];
    }
    return [
      parseInt(trimmed.slice(0, 2), 16),
      parseInt(trimmed.slice(2, 4), 16),
      parseInt(trimmed.slice(4, 6), 16),
    ];
  };
  const [r1, g1, b1] = parse(colorA);
  const [r2, g2, b2] = parse(colorB);
  const blend = (a, b) => Math.round(a * (1 - ratio) + b * ratio);
  return `#${[blend(r1, r2), blend(g1, g2), blend(b1, b2)]
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("")}`;
}

export function getChartPalette() {
  const accent = readThemeColor("--accent", "#236b38");
  const accentDark = readThemeColor("--accent-dark", "#174d2a");
  const accentBright = readThemeColor("--accent-bright", "#ffb13d");
  return [
    accent,
    accentBright,
    accentDark,
    mixHex(accent, accentBright, 0.35),
    mixHex(accent, "#ffffff", 0.38),
    mixHex(accentBright, "#ffffff", 0.28),
  ];
}

export function formatPageInput(pages) {
  return [...new Set((pages || []).map((page) => Number(page)).filter((page) => page > 0))]
    .sort((a, b) => a - b)
    .join(", ");
}

export function parsePageInput(value, maxPage = 0) {
  const trimmed = value.trim();
  if (!trimmed) {
    return { pages: [], errorKey: "" };
  }

  const pages = [];
  const tokens = trimmed.split(/[\s,;]+/).filter(Boolean);
  for (const token of tokens) {
    const rangeMatch = token.match(/^(\d+)\s*[-–]\s*(\d+)$/);
    const singleMatch = token.match(/^\d+$/);
    if (!rangeMatch && !singleMatch) {
      return { pages: [], errorKey: "analysis.pageInputInvalid" };
    }

    if (rangeMatch) {
      let start = Number(rangeMatch[1]);
      let end = Number(rangeMatch[2]);
      if (start > end) {
        [start, end] = [end, start];
      }
      for (let page = start; page <= end; page += 1) {
        pages.push(page);
      }
    } else {
      pages.push(Number(token));
    }
  }

  const uniquePages = [...new Set(pages)].sort((a, b) => a - b);
  if (uniquePages.some((page) => page < 1 || (maxPage && page > maxPage))) {
    return { pages: [], errorKey: "analysis.pageInputOutOfRange" };
  }

  return { pages: uniquePages, errorKey: "" };
}

export function assetUrl(path) {
  const base = (import.meta.env?.BASE_URL || "/").replace(/\/?$/, "/");
  return `${base}${String(path || "").replace(/^\/+/, "")}`;
}
