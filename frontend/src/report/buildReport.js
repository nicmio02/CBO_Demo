import { getLocale } from "../i18n";
import { cssString, escapeHtml, readReportTheme, REPORT_FONT_URL, reportSection } from "./html";
import { buildReportRadarCharts, getReportTargetNames } from "./radarSvg";
import { reportStyles } from "./reportStyles";
import {
  buildAverageUse,
  buildCalculationsAppendix,
  buildCriteriaPerUse,
  buildDistanceTable,
  buildMeasuredValuesMatrix,
  buildMethodFootnote,
  buildMethodology,
  buildNormOverrides,
  buildNotes,
  buildOverviewMatrix,
} from "./sections";

const cbcLogoUrl = "/assets/cbc_logo.png";

// More sample chips than this crowd the header; the count says the rest.
const HEADER_SAMPLE_CHIPS = 12;

// The report is one self-contained HTML document, previewed in an iframe and
// saved as PDF through the browser's print dialog.
//
// detail "summary": score overview, optional charts, distance to the norm,
//   notes and methodology.
// detail "detailed": the same, plus whichever of `sections.criteria` (the
//   criteria per use in `uses`, or each sample's best use when `uses` is
//   empty), `sections.measured` (every measured value, samples side by side)
//   and `sections.calculations` (how converted values were calculated) is on.
// Notes on values worth checking come last, before the methodology.
export function buildReport({
  title,
  detail = "summary",
  sections = {},
  samples,
  detailSamples = samples,
  targets,
  targetSummaries,
  colors,
  rules = null,
  uses = [],
  distances = [],
  normOverrides = [],
  sortRows = (rows) => rows,
  language,
  t,
}) {
  const logoUrl = new URL(cbcLogoUrl, window.location.href).href;
  const generatedAt = new Intl.DateTimeFormat(getLocale(language), {
    dateStyle: "long",
    timeStyle: "short",
  }).format(new Date());
  const targetNames = getReportTargetNames(targets, targetSummaries);

  const metaParts = [
    generatedAt,
    `${samples.length} ${t("common.samples").toLowerCase()}`,
    rules?.version ? t("report.rulesVersion", { name: rules.name || "", version: rules.version }) : "",
    normOverrides.length ? t("norms.reportMeta", { count: normOverrides.length }) : "",
  ].filter(Boolean);
  const sampleChips =
    samples.length <= HEADER_SAMPLE_CHIPS
      ? `<div class="sample-list">${samples.map((sample) => `<span>${escapeHtml(sample.display_name)}</span>`).join("")}</div>`
      : "";

  const detailed = detail === "detailed";
  const body = [
    reportSection(t("norms.reportTitle"), buildNormOverrides({ overrides: normOverrides, language, t })),
    reportSection(t("report.overviewTitle"), buildOverviewMatrix({ samples, targetNames, language, t })),
    samples.length > 1
      ? reportSection(t("report.averageBestUse"), buildAverageUse({ targetSummaries, language, t }))
      : "",
    sections.charts
      ? reportSection(
          t("dashboard.suitabilityProfile"),
          buildReportRadarCharts({ targets, samples, targetSummaries, colors, t }),
        )
      : "",
    sections.distance
      ? reportSection(
          t("dashboard.distanceTitle"),
          distances.map((distance) => buildDistanceTable({ distance, language, t })).join(""),
        )
      : "",
    detailed && sections.criteria
      ? reportSection(
          t("report.criteria.title"),
          buildCriteriaPerUse({ samples: detailSamples, uses, targetNames, language, t }),
          { pageBreak: true },
        )
      : "",
    detailed && sections.measured
      ? reportSection(
          t("transparency.measuredTitle"),
          buildMeasuredValuesMatrix({ samples: detailSamples, sortRows, language, t }),
        )
      : "",
    detailed && sections.calculations
      ? reportSection(
          t("report.calculations.title"),
          buildCalculationsAppendix({ samples: detailSamples, sortRows, language, t }),
        )
      : "",
    sections.notes
      ? reportSection(t("report.notes.title"), buildNotes({ samples: detailSamples, targetNames, language, t }))
      : "",
    sections.methodology ? reportSection(t("report.method.title"), buildMethodology(t)) : "",
    buildMethodFootnote({ samples: [...samples, ...detailSamples], t }),
  ].join("");

  const pageCounter = t("report.pageOf")
    .split(/(\{page\}|\{pages\})/)
    .filter(Boolean)
    .map((part) => (part === "{page}" ? "counter(page)" : part === "{pages}" ? "counter(pages)" : cssString(part)))
    .join(" ");

  return `
    <!doctype html>
    <html lang="${escapeHtml(language)}">
      <head>
        <meta charset="utf-8" />
        <title>${escapeHtml(title)}</title>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
        <link rel="stylesheet" href="${REPORT_FONT_URL}" />
        <style>${reportStyles(readReportTheme(), title, pageCounter)}</style>
      </head>
      <body>
        <main class="report-page">
          <header class="report-header">
            <div class="brand">
              <img src="${logoUrl}" alt="CBC" />
              <div><strong>CBC</strong><span>${escapeHtml(t("report.brandSubtitle"))}</span></div>
            </div>
            <h1>${escapeHtml(title)}</h1>
            <p class="meta">${metaParts.map(escapeHtml).join(" &middot; ")}</p>
            ${sampleChips}
          </header>
          ${body}
        </main>
      </body>
    </html>
  `;
}
