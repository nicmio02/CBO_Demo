import { getLocale } from "../i18n";
import {
  describeConversion,
  describeGrainSize,
  describeLabDisagreement,
  describePlausibility,
  formatCoverageCount,
  formatNorm,
  formatNormGap,
  getCriteria,
  getMethodNote,
  getPlausibilityWarnings,
  hasNoMeasuredCriteria,
  isLowCoverage,
  METHOD_NOTE_PARAMETERS,
  provenanceFor,
  splitCriteria,
} from "../transparency";
import { formatParameterName, formatValue } from "../utils";
import { clampUnitScore, escapeHtml } from "./html";
import { getReportSampleScore } from "./radarSvg";

// HTML builders for the report's sections. Each returns a string ("" when it
// has nothing to show) and is placed by buildReport.

// The overview matrix puts this many samples side by side before starting a
// new table; more columns no longer fit an A4 page.
const MATRIX_SAMPLES_PER_TABLE = 5;

// "*" after a sample name or lutum value when lutum, silt and sand add up to
// more than 100 % from the method difference; buildMethodFootnote explains it.
const METHOD_STAR = `<sup class="method-star">*</sup>`;
const sampleStar = (sample) => (getMethodNote(sample) ? METHOD_STAR : "");
const valueStar = (sample, parameter) =>
  getMethodNote(sample) && METHOD_NOTE_PARAMETERS.includes(parameter) ? METHOD_STAR : "";

// The footnote for every "*" in the report, placed at the very end. "" when no
// sample has one.
export function buildMethodFootnote({ samples, t }) {
  if (!(samples || []).some(getMethodNote)) {
    return "";
  }
  return `<p class="report-small-note report-method-footnote">* ${escapeHtml(t("report.methodNote"))}</p>`;
}

// null is a target with no measured criterion ("–"), never 0%.
export function formatPercentScore(value, language) {
  if (value == null) {
    return "–";
  }
  return `${Math.round(clampUnitScore(value) * 100).toLocaleString(getLocale(language), {
    maximumFractionDigits: 0,
  })}%`;
}

function chunk(list, size) {
  const chunks = [];
  for (let start = 0; start < list.length; start += size) {
    chunks.push(list.slice(start, start + size));
  }
  return chunks;
}

// Best target first: highest score, then the one resting on more criteria.
// A target with no measured criterion has score null and goes last.
export function rankTargetsForSample(sample, targetNames) {
  return targetNames
    .map((target) => {
      const coverage = sample?.coverage?.[target] ?? null;
      return {
        target,
        score: hasNoMeasuredCriteria(coverage) ? null : getReportSampleScore(sample, target),
        coverage,
      };
    })
    .sort(
      (a, b) =>
        (b.score ?? -1) - (a.score ?? -1) || Number(b.coverage?.fraction ?? 0) - Number(a.coverage?.fraction ?? 0),
    );
}

function scoreCell(sample, target, isBest, language, t) {
  const coverage = sample?.coverage?.[target] ?? null;
  const noData = hasNoMeasuredCriteria(coverage);
  const classes = ["score-cell", isBest ? "is-best" : "", noData ? "is-no-data" : ""]
    .filter(Boolean)
    .join(" ");
  const count = coverage?.criteria_total
    ? `${coverage.criteria_present ?? 0}/${coverage.criteria_total}`
    : "";
  const score = noData ? null : getReportSampleScore(sample, target);
  const label = formatPercentScore(score, language);
  const title = noData ? t("transparency.noDataLong") : coverage?.criteria_total ? formatCoverageCount(coverage, t) : "";
  return `<td class="${classes}" title="${escapeHtml(title)}"><b>${escapeHtml(label)}</b>${count ? `<small>${escapeHtml(count)}</small>` : ""}</td>`;
}

export function buildOverviewMatrix({ samples, targetNames, language, t }) {
  if (!samples.length || !targetNames.length) {
    return "";
  }
  const bestBySample = new Map(
    samples.map((sample) => [
      sample.sample_id,
      rankTargetsForSample(sample, targetNames).find((entry) => entry.score != null)?.target,
    ]),
  );
  const tables = chunk(samples, MATRIX_SAMPLES_PER_TABLE).map((group) => {
    const head = group.map((sample) => `<th class="num">${escapeHtml(sample.display_name)}${sampleStar(sample)}</th>`).join("");
    const rows = targetNames
      .map((target) => {
        const cells = group
          .map((sample) => scoreCell(sample, target, bestBySample.get(sample.sample_id) === target, language, t))
          .join("");
        return `<tr><th scope="row">${escapeHtml(target)}</th>${cells}</tr>`;
      })
      .join("");
    return `<table class="report-matrix"><thead><tr><th>${escapeHtml(t("report.matrix.target"))}</th>${head}</tr></thead><tbody>${rows}</tbody></table>`;
  });
  return `${tables.join("")}<p class="report-small-note">${escapeHtml(t("report.matrix.legend"))}</p>`;
}

export function buildAverageUse({ targetSummaries, language, t }) {
  const rows = (targetSummaries || []).filter((summary) => summary.avg != null && Number.isFinite(Number(summary.avg)));
  if (!rows.length) {
    return "";
  }
  const rowHtml = rows.map((summary) => {
    const score = clampUnitScore(summary.avg);
    const criteria = summary.criteriaTotal ? t("dashboard.criteriaTotal", { total: summary.criteriaTotal }) : "";
    return `
      <div class="report-average-use-row">
        <span class="report-target-name"><strong>${escapeHtml(summary.name)}</strong>${
          criteria ? `<em class="report-coverage">${escapeHtml(criteria)}</em>` : ""
        }</span>
        <span class="report-average-use-track"><i style="width:${Math.max(3, score * 100).toFixed(1)}%"></i></span>
        <b>${escapeHtml(formatPercentScore(score, language))}</b>
      </div>
    `;
  });
  return `<div class="report-average-use-chart">${rowHtml.join("")}</div>`;
}

export function buildDistanceTable({ distance, language, t }) {
  const features = distance?.data?.features || [];
  if (!features.length) {
    return "";
  }
  const percent = (value) =>
    `${Math.abs(Number(value) || 0).toLocaleString(getLocale(language), { maximumFractionDigits: 1 })}%`;
  // Unknown directions are printed as the API sends them, not as an i18n key.
  const direction = (value) => {
    const key = `report.distance.direction.${value}`;
    return t(key) === key ? value : t(key);
  };
  const rows = features
    .map((feature) => {
      const failing = feature.status === "Failing";
      return `
        <tr>
          <td>${escapeHtml(formatParameterName(feature.feature))}</td>
          <td class="result-${failing ? "fail" : "pass"}">${failing ? "✗" : "✓"} ${escapeHtml(t(failing ? "transparency.result.fail" : "transparency.result.pass"))}</td>
          <td>${escapeHtml(direction(feature.direction))}</td>
          <td class="num">${escapeHtml(percent(feature.distance_pct))}</td>
          <td class="num">${escapeHtml(String(feature.count ?? ""))}</td>
        </tr>
      `;
    })
    .join("");
  return `
    <p class="report-lead">${escapeHtml(t("report.distance.lead", { target: distance.target }))}</p>
    <table>
      <thead><tr>
        <th>${escapeHtml(t("transparency.col.parameter"))}</th>
        <th>${escapeHtml(t("transparency.col.result"))}</th>
        <th>${escapeHtml(t("report.distance.direction.label"))}</th>
        <th class="num">${escapeHtml(t("report.distance.amount"))}</th>
        <th class="num">${escapeHtml(t("report.distance.samples"))}</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

// What-if norms: the report must never show changed norms as if they were the
// standard ones, so every override is listed with its default.
export function buildNormOverrides({ overrides, language, t }) {
  if (!overrides?.length) {
    return "";
  }
  const rows = overrides
    .map(
      (item) => `
        <tr>
          <td>${escapeHtml(item.target)}</td>
          <td>${escapeHtml(formatParameterName(item.parameter))}</td>
          <td>${escapeHtml(formatNorm({ min: item.defaultMin, max: item.defaultMax, unit: item.unit }, language))}</td>
          <td><strong>${escapeHtml(formatNorm({ min: item.min, max: item.max, unit: item.unit }, language))}</strong></td>
        </tr>
      `,
    )
    .join("");
  return `
    <p class="norm-changed">${escapeHtml(t("norms.reportIntro"))}</p>
    <table>
      <thead><tr>
        <th>${escapeHtml(t("norms.reportTarget"))}</th>
        <th>${escapeHtml(t("manual.parameter"))}</th>
        <th>${escapeHtml(t("norms.default"))}</th>
        <th>${escapeHtml(t("norms.used"))}</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

export function buildMethodology(t) {
  return `
    <div class="report-methodology">
      <h3>${escapeHtml(t("report.method.dataTitle"))}</h3>
      <p>${escapeHtml(t("report.method.data"))}</p>
      <h3>${escapeHtml(t("report.method.scoreTitle"))}</h3>
      <p>${escapeHtml(t("transparency.howScoreWorksBody"))}</p>
      <p>${escapeHtml(t("transparency.missingIsUnknown"))}</p>
      <h3>${escapeHtml(t("report.method.weightsTitle"))}</h3>
      <p>${escapeHtml(t("report.method.weights"))}</p>
      <h3>${escapeHtml(t("report.method.disclaimerTitle"))}</h3>
      <p>${escapeHtml(t("report.method.disclaimer"))}</p>
    </div>
  `;
}

const RESULT_GLYPH = { pass: "✓", fail: "✗", unscored: "–", missing: "–" };

function provenanceText(row, language, t) {
  const provenance = provenanceFor(row);
  if (!provenance) {
    return "";
  }
  const conversion = describeConversion(row, language);
  const parts = [];
  if (provenance.calculation_detail) {
    parts.push(provenance.calculation_detail);
  } else if (conversion.original && conversion.changed) {
    parts.push(`${conversion.original} → ${conversion.scored}`);
  }
  if (provenance.merge) {
    parts.push(
      t(`transparency.provenance.mergeResolution.${provenance.merge.resolution}`, {
        other: [formatValue(provenance.merge.other_value, language), provenance.merge.other_unit].filter(Boolean).join(" "),
      }),
    );
  }
  if (provenance.source_document_title && provenance.source_document_title !== row.document_title) {
    parts.push(provenance.source_document_title);
  }
  return parts.join(" · ");
}

function criteriaTable(criteria, sample, language, t) {
  const scored = criteria.filter((criterion) => criterion.result !== "missing");
  if (!scored.length) {
    return `<p class="muted">${escapeHtml(t("transparency.noScoredCriteria"))}</p>`;
  }
  const rows = scored
    .map(
      (criterion) => `
        <tr>
          <td>${escapeHtml(formatParameterName(criterion.parameter))}</td>
          <td class="num">${escapeHtml(formatValue(criterion.value, language))}${criterion.unit ? ` <span class="muted">${escapeHtml(criterion.unit)}</span>` : ""}${valueStar(sample, criterion.parameter)}</td>
          <td>${escapeHtml(formatNorm(criterion, language))}${
            criterion.basis && criterion.basis !== "-"
              ? ` <span class="muted">${escapeHtml(t("transparency.basis", { basis: criterion.basis.toUpperCase() }))}</span>`
              : ""
          }${
            criterion.normOverridden
              ? ` <span class="norm-changed">${escapeHtml(
                  t("norms.reportChanged", {
                    norm: formatNorm({ ...criterion, min: criterion.defaultMin, max: criterion.defaultMax }, language),
                  }),
                )}</span>`
              : ""
          }</td>
          <td class="num">${escapeHtml(formatValue(criterion.weight, language))}</td>
          <td class="result-${criterion.result}">${RESULT_GLYPH[criterion.result]} ${escapeHtml(t(`transparency.result.${criterion.result}`))}</td>
          <td>${escapeHtml(formatNormGap(criterion, language, t))}</td>
        </tr>
      `,
    )
    .join("");
  return `
    <table class="report-criteria">
      <thead><tr>
        <th>${escapeHtml(t("transparency.col.parameter"))}</th>
        <th class="num">${escapeHtml(t("common.value"))}</th>
        <th>${escapeHtml(t("transparency.col.norm"))}</th>
        <th class="num">${escapeHtml(t("transparency.col.weight"))}</th>
        <th>${escapeHtml(t("transparency.col.result"))}</th>
        <th>${escapeHtml(t("transparency.col.gap"))}</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function missingList(missing, language, t) {
  if (!missing.length) {
    return "";
  }
  const items = missing
    .map((criterion) => `${formatParameterName(criterion.parameter)} (${formatNorm(criterion, language)})`)
    .join(", ");
  return `<p class="report-missing"><b>${escapeHtml(t("transparency.missingTitle", { count: missing.length }))}:</b> ${escapeHtml(items)}</p>`;
}

// One block per sample and use: the criteria with their distance to the norm,
// then what was not measured. `uses` is a list of target names, or null for
// each sample's own best use.
export function buildCriteriaPerUse({ samples, uses, targetNames, language, t }) {
  const blocks = (uses?.length ? uses : [null])
    .flatMap((use) =>
      samples.map((sample) => {
        const target = use ?? rankTargetsForSample(sample, targetNames).find((entry) => entry.score != null)?.target;
        return target ? criteriaBlock(sample, target, language, t) : "";
      }),
    )
    .filter(Boolean);
  return blocks.join("");
}

function criteriaBlock(sample, target, language, t) {
  const coverage = sample?.coverage?.[target] ?? null;
  const noData = hasNoMeasuredCriteria(coverage);
  const score = noData ? null : getReportSampleScore(sample, target);
  const count = noData ? t("transparency.noDataLong") : formatCoverageCount(coverage, t);
  const incomplete = !noData && isLowCoverage(coverage) ? ` · ${t("transparency.incomplete")}` : "";
  const criteria = getCriteria(sample, target);
  return `
    <div class="report-target-block">
      <h3 class="report-target-heading">
        <span>${escapeHtml(sample.display_name)} · ${escapeHtml(target)}</span>
        <b>${escapeHtml(formatPercentScore(score, language))}</b>
      </h3>
      ${count ? `<p class="report-coverage-line">${escapeHtml(`${count}${incomplete}`)}</p>` : ""}
      ${criteria ? `${criteriaTable(criteria, sample, language, t)}${missingList(splitCriteria(criteria).missing, language, t)}` : ""}
    </div>
  `;
}

const hasValue = (row) => row != null && row.value != null && row.value !== "";

// Every measured value in one table: parameters down, samples across (five per
// table, like the score matrix), with the source reports listed once below.
export function buildMeasuredValuesMatrix({ samples, sortRows = (rows) => rows, language, t }) {
  const bySample = samples.map((sample) => new Map((sample.scored_parameters || []).map((row) => [row.parameter, row])));
  const firstRows = new Map();
  samples.forEach((sample) =>
    (sample.scored_parameters || []).forEach((row) => {
      if (!firstRows.has(row.parameter)) {
        firstRows.set(row.parameter, row);
      }
    }),
  );
  if (!firstRows.size) {
    return "";
  }
  const parameters = sortRows([...firstRows.values()]);
  const columns = samples.map((sample, index) => ({ sample, values: bySample[index] }));
  const tables = chunk(columns, MATRIX_SAMPLES_PER_TABLE).map((group) => {
    const head = group.map(({ sample }) => `<th class="num">${escapeHtml(sample.display_name)}${sampleStar(sample)}</th>`).join("");
    // A parameter none of this table's samples has is left out.
    const body = parameters
      .filter((parameter) => group.some(({ values }) => hasValue(values.get(parameter.parameter))))
      .map((parameter) => {
        const unit = parameter.unit || "";
        const cells = group
          .map(({ sample, values }) => {
            const row = values.get(parameter.parameter);
            if (!hasValue(row)) {
              return `<td class="num muted">–</td>`;
            }
            // A unit differing from the row's is printed with the value.
            const own = row.unit && row.unit !== unit ? ` ${row.unit}` : "";
            return `<td class="num">${escapeHtml(`${formatValue(row.value, language)}${own}`)}${valueStar(sample, parameter.parameter)}</td>`;
          })
          .join("");
        return `<tr><th scope="row">${escapeHtml(formatParameterName(parameter.parameter))}${unit ? ` <span class="muted">${escapeHtml(unit)}</span>` : ""}</th>${cells}</tr>`;
      })
      .join("");
    return `<table class="report-matrix report-values"><thead><tr><th>${escapeHtml(t("transparency.col.parameter"))}</th>${head}</tr></thead><tbody>${body}</tbody></table>`;
  });
  const sources = samples
    .map((sample) => {
      const titles = [...new Set((sample.scored_parameters || []).map((row) => row.document_title).filter(Boolean))];
      return titles.length ? `${sample.display_name}: ${titles.join(", ")}` : "";
    })
    .filter(Boolean);
  return `${tables.join("")}${
    sources.length
      ? `<p class="report-small-note"><b>${escapeHtml(t("report.measured.sources"))}:</b> ${escapeHtml(sources.join(" · "))}</p>`
      : ""
  }`;
}

// How each converted or merged value was arrived at; only rows with something
// to say.
export function buildCalculationsAppendix({ samples, sortRows = (rows) => rows, language, t }) {
  const rows = samples.flatMap((sample) =>
    sortRows(sample.scored_parameters || [])
      .map((row) => ({ sample, row, text: provenanceText(row, language, t) }))
      .filter(({ text }) => text),
  );
  if (!rows.length) {
    return "";
  }
  const body = rows
    .map(
      ({ sample, row, text }) => `
        <tr>
          <td>${escapeHtml(sample.display_name)}</td>
          <td>${escapeHtml(formatParameterName(row.parameter))}</td>
          <td class="report-calculation">${escapeHtml(text)}</td>
        </tr>
      `,
    )
    .join("");
  return `
    <table class="report-calculations">
      <thead><tr>
        <th>${escapeHtml(t("common.sample"))}</th>
        <th>${escapeHtml(t("transparency.col.parameter"))}</th>
        <th>${escapeHtml(t("transparency.howCalculated"))}</th>
      </tr></thead>
      <tbody>${body}</tbody>
    </table>
  `;
}

// Everything worth checking, one line per sample: incomplete grain size,
// implausible values, a best use resting on few criteria, and labs that
// disagree. "" when there is nothing to say.
export function buildNotes({ samples, targetNames, language, t }) {
  const items = samples
    .map((sample) => {
      const parts = [];
      const grainSize = describeGrainSize(sample.grain_size, t);
      if (grainSize) {
        parts.push(`${grainSize.short} (${grainSize.found})`);
      }
      getPlausibilityWarnings(sample).forEach((warning) =>
        parts.push(describePlausibility(warning, t, language, { short: true })),
      );
      const best = rankTargetsForSample(sample, targetNames).find((entry) => entry.score != null);
      if (best && isLowCoverage(best.coverage)) {
        parts.push(
          t("report.notes.lowCoverage", {
            target: best.target,
            count: `${best.coverage.criteria_present ?? 0}/${best.coverage.criteria_total}`,
          }),
        );
      }
      (sample.scored_parameters || []).forEach((row) => {
        const disagreement = describeLabDisagreement(row, language);
        if (disagreement) {
          parts.push(
            t(`transparency.labDisagreement.${disagreement.resolution}`, {
              parameter: formatParameterName(row.parameter),
              ...disagreement,
            }),
          );
        }
      });
      return parts.length
        ? `<li><b>${escapeHtml(sample.display_name)}</b> – ${parts.map(escapeHtml).join(" · ")}</li>`
        : "";
    })
    .filter(Boolean);
  if (!items.length) {
    return "";
  }
  return `
    <p class="report-small-note">${escapeHtml(t("report.notes.intro"))}</p>
    <ul class="report-notes">${items.join("")}</ul>
  `;
}
