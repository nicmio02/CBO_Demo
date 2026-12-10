import { cssString } from "./html";

// The report's <style> block. `footerTitle` and `pageCounter` become @page
// margin boxes: the title bottom-left, "Pagina X van Y" bottom-right (live page
// counters work in Chrome/Edge; other browsers simply print no footer).
export function reportStyles(theme, footerTitle, pageCounter) {
  return `
    :root {
      --accent: ${theme.accent};
      --accent-dark: ${theme.accentDark};
      --accent-soft: ${theme.accentSoft};
      --text: ${theme.text};
      --muted: ${theme.muted};
      --line: ${theme.line};
      --bg: ${theme.bg};
      --surface-soft: ${theme.surfaceSoft};
      --radius-card: ${theme.radiusCard};
      --font-body: ${theme.fontBody};
      --font-display: ${theme.fontDisplay};
      --warn: #9a6415;
      --warn-soft: #fbf1df;
      --fail: #a33a2c;
    }
    @page {
      size: A4;
      margin: 16mm 14mm 18mm;
      @bottom-left {
        content: ${cssString(footerTitle)};
        color: var(--muted);
        font-family: var(--font-body);
        font-size: 8pt;
      }
      @bottom-right {
        content: ${pageCounter};
        color: var(--muted);
        font-family: var(--font-body);
        font-size: 8pt;
      }
    }
    * {
      box-sizing: border-box;
      print-color-adjust: exact;
      -webkit-print-color-adjust: exact;
    }
    body {
      margin: 0;
      color: var(--text);
      background: var(--bg);
      font-family: var(--font-body);
      font-size: 11px;
      line-height: 1.45;
    }
    .report-page {
      width: min(210mm, calc(100vw - 32px));
      min-height: 297mm;
      margin: 24px auto;
      padding: 16mm 14mm;
      border: 1px solid var(--line);
      border-radius: var(--radius-card);
      background: #ffffff;
    }
    .report-header {
      padding-bottom: 16px;
      border-bottom: 2px solid var(--accent);
    }
    .brand { display: flex; align-items: center; gap: 10px; }
    .brand img { width: 36px; height: 36px; object-fit: contain; }
    .brand strong {
      display: block;
      color: var(--accent);
      font-family: var(--font-display);
      font-size: 14px;
      font-weight: 800;
      line-height: 1.1;
    }
    .brand span,
    .eyebrow {
      display: block;
      color: var(--muted);
      font-size: 9.5px;
      font-weight: 800;
      letter-spacing: .08em;
      text-transform: uppercase;
    }
    h1 {
      margin: 20px 0 6px;
      font-family: var(--font-display);
      font-size: 26px;
      font-weight: 800;
      line-height: 1.1;
    }
    h2 {
      margin: 0 0 10px;
      font-family: var(--font-display);
      font-size: 16px;
      font-weight: 800;
      line-height: 1.2;
    }
    h3 {
      margin: 16px 0 6px;
      font-family: var(--font-display);
      font-size: 12.5px;
      font-weight: 800;
      break-after: avoid;
      page-break-after: avoid;
    }
    p { margin: 0 0 6px; }
    .muted { color: var(--muted); }
    .norm-changed { color: #9a5b00; font-weight: 700; }
    .meta { margin: 0; color: var(--muted); }
    .sample-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; }
    .sample-list span {
      padding: 3px 9px;
      border: 1px solid var(--line);
      border-radius: 999px;
      background: var(--surface-soft);
      font-size: 10.5px;
      font-weight: 600;
    }
    .report-section { margin-top: 24px; }
    .report-section-title { break-after: avoid; page-break-after: avoid; }
    .report-section-whole { break-inside: avoid; page-break-inside: avoid; }
    .report-page-break { break-before: page; page-break-before: always; }
    .report-lead { color: var(--muted); }

    table { width: 100%; border-collapse: collapse; font-size: 10.5px; }
    thead { display: table-header-group; }
    tr { break-inside: avoid; page-break-inside: avoid; }
    th, td { padding: 6px 7px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
    thead th { background: var(--surface-soft); font-weight: 700; }
    .num { text-align: right; white-space: nowrap; }
    .result-pass { white-space: nowrap; }
    .result-fail { color: var(--fail); font-weight: 700; white-space: nowrap; }
    .result-unscored, .result-missing { color: var(--muted); white-space: nowrap; }

    .report-matrix + .report-matrix { margin-top: 12px; }
    .report-matrix tbody th { font-weight: 600; }
    .report-matrix thead th.num { max-width: 90px; overflow-wrap: anywhere; }
    /* Score and "n/m" on one line keeps all fifteen targets on one page. */
    .report-matrix th, .report-matrix td { padding: 4px 7px; }
    .score-cell { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .score-cell b { font-weight: 600; }
    .score-cell small { margin-left: 5px; color: var(--muted); font-size: 9px; }
    .score-cell.is-best { background: var(--accent-soft); }
    .score-cell.is-best b { color: var(--accent-dark); font-weight: 800; }
    .score-cell.is-no-data b { color: var(--muted); font-weight: 600; }

    .report-average-use-chart,
    .report-radar-card {
      padding: 14px;
      border: 1px solid var(--line);
      border-radius: var(--radius-card);
      background: #ffffff;
      box-decoration-break: clone;
      -webkit-box-decoration-break: clone;
    }
    .report-average-use-chart > :first-child { break-before: avoid; page-break-before: avoid; }
    .report-average-use-chart { display: grid; gap: 9px; }
    .report-average-use-row {
      display: grid;
      grid-template-columns: minmax(140px, 230px) minmax(180px, 1fr) 44px;
      gap: 12px;
      align-items: center;
      font-size: 10.5px;
      break-inside: avoid;
      page-break-inside: avoid;
    }
    .report-target-name { display: grid; min-width: 0; }
    .report-average-use-row strong {
      overflow: hidden;
      font-weight: 600;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .report-average-use-row b { color: var(--accent); font-weight: 800; text-align: right; }
    .report-average-use-track {
      display: block;
      height: 10px;
      overflow: hidden;
      border-radius: 999px;
      background: var(--accent-soft);
    }
    .report-average-use-track i {
      display: block;
      height: 100%;
      border-radius: inherit;
      background: var(--accent);
    }
    .report-coverage {
      display: block;
      margin-top: 1px;
      color: var(--muted);
      font-size: 9px;
      font-style: normal;
      font-weight: 500;
      font-variant-numeric: tabular-nums;
    }

    /* One radar per sample, two per row; the SVG prints at about half its
       viewBox size, so the label sizes below are set for that scale. */
    .report-radar-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 14px; }
    .report-radar-grid.is-single { grid-template-columns: minmax(0, 500px); justify-content: center; }
    .report-radar-grid + .radar-zone-legend { margin-top: 10px; }
    .report-radar-card { display: grid; gap: 6px; align-content: start; break-inside: avoid; page-break-inside: avoid; }
    .report-radar-card svg { display: block; width: 100%; margin: 0 auto; }
    .radar-title {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
      font-family: var(--font-display);
      font-size: 11px;
      font-weight: 800;
      overflow-wrap: anywhere;
    }
    .radar-title i { flex: none; width: 10px; height: 10px; border-radius: 999px; }
    .radar-zone { stroke: none; stroke-width: 0; }
    .radar-grid { fill: none; stroke: var(--line); stroke-width: 1.2; }
    .radar-spoke { stroke: var(--line); stroke-width: 1.2; }
    .radar-series { fill-opacity: .25; stroke-width: 2.4; }
    .radar-label { fill: var(--text); font-family: var(--font-display); font-size: 15px; font-weight: 700; }
    .radar-label.is-no-data { fill: var(--muted); font-weight: 500; }
    .radar-tick-label { fill: var(--muted); font-size: 12px; font-weight: 600; text-anchor: middle; dominant-baseline: middle; }
    .radar-zone-legend {
      display: flex;
      flex-wrap: wrap;
      gap: 6px 14px;
      align-items: center;
      color: var(--muted);
      font-size: 10px;
      font-weight: 600;
      justify-content: center;
    }
    .radar-zone-legend span { display: inline-flex; align-items: center; gap: 6px; }
    .radar-zone-legend i { display: inline-block; width: 16px; height: 9px; border-radius: 3px; }

    .report-target-block { margin-top: 12px; }
    .report-target-block:first-child { margin-top: 0; }
    .report-target-heading {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      margin: 0 0 2px;
      padding-bottom: 4px;
      border-bottom: 1px solid var(--accent);
    }
    .report-target-heading b { color: var(--accent-dark); }
    .report-coverage-line { color: var(--muted); font-size: 10px; }
    .report-criteria { margin-top: 4px; }
    .report-missing { margin-top: 6px; color: var(--muted); font-size: 10px; }
    .report-missing b { color: var(--text); }
    .report-calculation { color: var(--muted); font-size: 9.5px; }
    .report-methodology h3:first-child { margin-top: 0; }
    .report-small-note { margin: 6px 0 0; color: var(--muted); font-size: 10px; }
    .method-star { margin-left: 1px; color: var(--muted); font-size: 8px; }
    .report-method-footnote { margin-top: 18px; break-inside: avoid; page-break-inside: avoid; }
    .report-values td.muted { color: var(--muted); }
    .report-values tbody th .muted { font-weight: 500; }
    .report-notes { margin: 6px 0 0; padding-left: 18px; font-size: 10px; }
    .report-notes li { margin-bottom: 3px; break-inside: avoid; page-break-inside: avoid; }

    @media print {
      body { background: #ffffff; }
      .report-page {
        width: auto;
        min-height: 0;
        margin: 0;
        padding: 0;
        border: 0;
        border-radius: 0;
      }
    }
  `;
}
