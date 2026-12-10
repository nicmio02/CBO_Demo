import { mixHex, readThemeColor } from "../utils";

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

// A quoted CSS string for text written into the report's <style> block, where
// HTML escaping does not apply: quotes and backslashes are escaped, and "<" is
// escaped so a title can never close the style element.
export function cssString(value) {
  const escaped = String(value ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/"/g, '\\"')
    .replace(/[\r\n]+/g, " ")
    .replace(/</g, "\\3C ");
  return `"${escaped}"`;
}

export function reportSection(title, body, { avoidBreak = false, pageBreak = false, className = "" } = {}) {
  if (!body) {
    return "";
  }
  const classes = [
    "report-section",
    avoidBreak ? "report-section-whole" : "",
    pageBreak ? "report-page-break" : "",
    className,
  ].filter(Boolean);
  return `<section class="${classes.join(" ")}"><h2 class="report-section-title">${escapeHtml(title)}</h2>${body}</section>`;
}

export function clampUnitScore(value) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) {
    return 0;
  }
  return Math.max(0, Math.min(numeric, 1));
}

export function reportHexColor(value, fallback = "#236b38") {
  return /^#[0-9a-f]{6}$/i.test(value || "") ? value : fallback;
}

export const REPORT_FONT_URL =
  "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Inter+Tight:wght@600;700;800&display=swap";

// The report is rendered in an iframe that cannot see the app's stylesheet,
// so the live theme tokens (including a tenant's accent set by applyTheme) are
// copied in. Values are validated because they are written into a <style>.
export function readReportTheme() {
  const color = (name, fallback) => reportHexColor(readThemeColor(name, fallback), fallback);
  const font = (name, fallback) => {
    const value = readThemeColor(name, fallback);
    return /^[\w\s"',+-]+$/.test(value) ? value : fallback;
  };
  const length = (name, fallback) => {
    const value = readThemeColor(name, fallback);
    return /^\d+(\.\d+)?(px|rem)$/.test(value) ? value : fallback;
  };
  const accent = color("--accent", "#236b38");
  return {
    accent,
    accentDark: color("--accent-dark", "#174d2a"),
    accentSoft: mixHex(accent, "#ffffff", 0.86),
    text: color("--text", "#12351f"),
    muted: color("--muted", "#7d8780"),
    line: color("--line", "#e0e9df"),
    bg: color("--bg", "#f6f8f5"),
    surfaceSoft: color("--surface-soft", "#f7f9f8"),
    radiusCard: length("--radius-card", "10px"),
    fontBody: font("--font-body", '"Inter", "Segoe UI", sans-serif'),
    fontDisplay: font("--font-display", '"Inter Tight", "Inter", "Segoe UI", sans-serif'),
  };
}
