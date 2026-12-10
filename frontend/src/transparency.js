import { DEFAULT_LANGUAGE } from "./i18n";
import { formatValue } from "./utils";

// Helpers behind the score breakdown (ScoreDetailPanel) and the report. The
// fields they read (`sample.criteria`, `row.provenance`) are described in
// TRANSPARENCY_API_CONTRACT.md; every one is optional, so callers must cope
// with a null return and fall back to scores, coverage and measured values.

// A score is normalised only over the criteria a sample has a value for, so a
// score resting on less than half the target's criteria weight is flagged.
export const LOW_COVERAGE_THRESHOLD = 0.5;

// run_cbc's "no limit" sentinels: Min 0 means no lower limit, Max 999999 no
// upper limit. The contract asks for null, but a straight port of the testing
// site's score_sample would still send these.
const UPPER_SENTINEL = 999999;

// run_cbc stores a missing sample value as -1.
const MISSING_VALUE = -1;

const RESULT_ORDER = { fail: 0, pass: 1, unscored: 2, missing: 3 };

function toNumber(value) {
  if (value == null || value === "") {
    return null;
  }
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : null;
}

export function isLowCoverage(coverage) {
  const fraction = typeof coverage === "number" ? coverage : toNumber(coverage?.fraction);
  return fraction != null && fraction < LOW_COVERAGE_THRESHOLD;
}

// run_cbc returns 0 for a target when the sample has a value for none of its
// criteria. That 0 means "no data", not "fails", so it is shown as "–" and
// left out of averages, rankings and "best".
export function hasNoMeasuredCriteria(coverage) {
  return coverage != null && typeof coverage === "object" && toNumber(coverage.criteria_present) === 0;
}

// The sample's score for a target as a number, or null when it has no score
// or rests on no measured criterion.
export function measuredScore(sample, target) {
  if (hasNoMeasuredCriteria(sample?.coverage?.[target])) {
    return null;
  }
  return toNumber(sample?.scores?.[target]);
}

// Mean coverage over several samples for one target, shaped like CoverageOut so
// the averaged sample can be shown with the same labels as a single one.
export function averageCoverage(samples, target) {
  const entries = samples.map((sample) => sample?.coverage?.[target]).filter(Boolean);
  if (!entries.length) {
    return null;
  }
  const mean = (key) =>
    entries.reduce((sum, entry) => sum + (toNumber(entry[key]) ?? 0), 0) / entries.length;
  return {
    fraction: mean("fraction"),
    criteria_present: Math.round(mean("criteria_present")),
    criteria_total: Math.max(...entries.map((entry) => toNumber(entry.criteria_total) ?? 0)),
  };
}

// Grain-size canonicals carry their basis in the unit ("% MD"), but others such
// as Gloeiverlies are stored as a bare "%", which read as a different basis
// from the norm's "on DS basis" next to it.
function unitWithBasis(unit, basis) {
  return unit === "%" && (basis === "ds" || basis === "md") ? `% ${basis.toUpperCase()}` : unit;
}

function normalizeCriterion(raw) {
  const min = toNumber(raw.min);
  const max = toNumber(raw.max);
  const rawValue = toNumber(raw.value);
  const value = rawValue === MISSING_VALUE ? null : rawValue;
  let result = "unscored";
  if (value == null) {
    result = "missing";
  } else if (raw.passed === 1 || raw.passed === true) {
    result = "pass";
  } else if (raw.passed === 0 || raw.passed === false) {
    result = "fail";
  }
  const basis = raw.basis || "";
  return {
    parameter: String(raw.parameter ?? ""),
    value,
    unit: unitWithBasis(raw.unit || "", basis),
    weight: toNumber(raw.weight) ?? 0,
    min: min != null && min > 0 ? min : null,
    max: max != null && max < UPPER_SENTINEL ? max : null,
    result,
    basis,
    normText: raw.norm_text || "",
    source: raw.source || "",
    status: raw.status || "",
    weightStatus: raw.weight_status || "",
    corrected: Boolean(raw.corrected),
    // What-if norms: min/max above are the changed limits, these the stored ones.
    normOverridden: Boolean(raw.norm_overridden),
    defaultMin: raw.default_min ?? null,
    defaultMax: raw.default_max ?? null,
  };
}

// The criteria behind one sample's score for one target, failures first (they
// explain the score), then passes, then criteria the sample has no value for.
// Returns null when the backend did not send a breakdown.
export function getCriteria(sample, target) {
  const list = sample?.criteria?.[target];
  if (!Array.isArray(list)) {
    return null;
  }
  return list
    .map(normalizeCriterion)
    .sort(
      (a, b) =>
        RESULT_ORDER[a.result] - RESULT_ORDER[b.result] ||
        b.weight - a.weight ||
        a.parameter.localeCompare(b.parameter),
    );
}

export function splitCriteria(criteria) {
  const groups = { pass: [], fail: [], unscored: [], missing: [] };
  (criteria || []).forEach((criterion) => groups[criterion.result].push(criterion));
  return groups;
}

export function formatNorm(criterion, language = DEFAULT_LANGUAGE) {
  const { min, max, unit, normText } = criterion;
  const number = (value) => formatValue(value, language);
  let norm = "";
  if (min != null && max != null) {
    norm = `${number(min)} – ${number(max)}`;
  } else if (min != null) {
    norm = `≥ ${number(min)}`;
  } else if (max != null) {
    norm = `≤ ${number(max)}`;
  } else {
    return normText || "–";
  }
  return unit ? `${norm} ${unit}` : norm;
}

// How far a value sits from its norm, in the criterion's own unit. Computed
// from value and limits rather than run_cbc's distance fields, whose shape
// (a number, or a pair of percentages for ranges) does not read well.
export function getNormGap(criterion) {
  const { value, min, max } = criterion;
  if (value == null || (min == null && max == null)) {
    return null;
  }
  if (min != null && value < min) {
    return { kind: "below", amount: min - value };
  }
  if (max != null && value > max) {
    return { kind: "above", amount: value - max };
  }
  const margins = [min != null ? value - min : null, max != null ? max - value : null].filter(
    (margin) => margin != null,
  );
  return { kind: "within", amount: Math.min(...margins) };
}

export function formatNormGap(criterion, language, t) {
  const gap = getNormGap(criterion);
  if (!gap) {
    return "–";
  }
  const amount = formatValue(gap.amount, language);
  const unit = criterion.unit ? ` ${criterion.unit}` : "";
  return t(`transparency.gap.${gap.kind}`, { amount, unit });
}

export function formatCoverageCount(coverage, t) {
  if (!coverage?.criteria_total) {
    return "";
  }
  return t("transparency.criteriaCounted", {
    present: coverage.criteria_present ?? 0,
    total: coverage.criteria_total,
  });
}

// The tooltip behind a "Sample incomplete" tag: the count and the weight
// share that put it under LOW_COVERAGE_THRESHOLD.
export function describeIncomplete(coverage, t) {
  const fraction = toNumber(coverage?.fraction);
  return t("transparency.incompleteTitle", {
    count: formatCoverageCount(coverage, t),
    percent: fraction == null ? "–" : Math.round(fraction * 100),
  });
}

export function provenanceFor(row) {
  return row?.provenance ?? null;
}

// The lab's value next to the scored one, both in the reader's locale.
// `changed` is false when the value was taken over as-is, so callers do not
// print "3.5 % → 3,5 %" for a value that differs only in formatting.
export function describeConversion(row, language = DEFAULT_LANGUAGE) {
  const provenance = provenanceFor(row);
  if (!provenance) {
    return null;
  }
  const join = (value, unit) => [formatValue(value, language), unit].filter(Boolean).join(" ");
  const originalNumber = toNumber(provenance.original_value);
  const scoredNumber = toNumber(row.value);
  const sameValue =
    originalNumber != null && scoredNumber != null
      ? Math.abs(originalNumber - scoredNumber) < 1e-9
      : String(provenance.original_value ?? "") === String(row.value ?? "");
  const sameUnit = (provenance.original_unit || "") === (row.unit || "");
  return {
    original: provenance.original_value != null && provenance.original_value !== ""
      ? join(provenance.original_value, provenance.original_unit)
      : "",
    scored: join(row.value, row.unit),
    changed: !(sameValue && sameUnit),
  };
}

// parameter -> scored row for one sample, so a criterion can be joined to the
// measured value's document and provenance.
export function indexScoredRows(rows) {
  return new Map((rows || []).map((row) => [String(row.parameter ?? ""), row]));
}

// The ranking lists only samples with complete grain size by default, since
// grain size weighs most in the scores. The filter applies only when at least
// one analysed sample is complete and one is not; a sample without a status
// counts as incomplete.
export function rankingGrainFilter(samples) {
  const complete = (samples || []).filter((sample) => sample.grain_size?.complete);
  const incompleteCount = (samples || []).length - complete.length;
  return { applies: complete.length > 0 && incompleteCount > 0, complete, incompleteCount };
}

// The grain-size warning: null when the sample has lutum, silt and sand (or
// when the API sent no status), otherwise the short text for a sample card and
// the long one with the consequence. `status` is GrainSizeOut from the API
// (backend/app/services/grain_size.py decides what counts as complete).
export function describeGrainSize(status, t) {
  if (!status || status.complete) {
    return null;
  }
  const parts = (status.found || []).map((part) => t(`transparency.grainSize.part.${part}`));
  const found = parts.length
    ? t("transparency.grainSize.foundOnly", { parts: parts.join(t("transparency.grainSize.and")) })
    : t("transparency.grainSize.foundNone");
  return {
    found,
    short: t("transparency.grainSize.short", { found }),
    long: t("transparency.grainSize.long", { found }),
  };
}

// One implausible-value warning (PlausibilityOut from the API; the rules are
// in pipeline/plausibility.py) as a sentence, or with `short` as a phrase for
// lists. The value itself is never changed, so callers add
// "transparency.plausibility.unchanged" where the reader needs to be told.
export function describePlausibility(warning, t, language = DEFAULT_LANGUAGE, { short = false } = {}) {
  if (!warning?.rule) {
    return "";
  }
  // A sum above 100 % with the lab's own clay value to compare is a method
  // difference, worded as such.
  const key = warning.rule === "sum_exceeds" && warning.related ? "sum_exceeds_methods" : warning.rule;
  return t(`transparency.plausibility.${short ? "short." : ""}${key}`, {
    parameter: warning.parameter,
    value: formatValue(warning.value, language),
    limit: formatValue(warning.limit, language),
    related: warning.related || "",
    relatedValue: formatValue(warning.related_value, language),
  });
}

// Two labs differing this much on a value both report (merged samples) gets a
// small note. The value used is unchanged: the mean for organische stof, the
// WBO's otherwise.
export const LAB_DISAGREEMENT_RATIO = 1.5;

// For a merged sample's scored row: {wbo, other, resolution} as display text
// when the WBO and BW values differ by LAB_DISAGREEMENT_RATIO or more, else
// null. Only percentages are compared; other units may not be comparable.
export function describeLabDisagreement(row, language = DEFAULT_LANGUAGE) {
  const provenance = provenanceFor(row);
  const merge = provenance?.merge;
  if (!merge || !["averaged", "wbo"].includes(merge.resolution)) {
    return null;
  }
  const units = [provenance.original_unit, merge.other_unit].map((unit) => String(unit || ""));
  if (!units.every((unit) => unit.includes("%"))) {
    return null;
  }
  const wbo = toNumber(provenance.original_value);
  const other = toNumber(merge.other_value);
  if (wbo == null || other == null || Math.min(wbo, other) <= 0) {
    return null;
  }
  if (Math.max(wbo, other) / Math.min(wbo, other) < LAB_DISAGREEMENT_RATIO) {
    return null;
  }
  return {
    wbo: `${formatValue(wbo, language)} %`,
    other: `${formatValue(other, language)} %`,
    used: `${formatValue(row.value, language)} %`,
    resolution: merge.resolution,
  };
}

// Lutum, silt and sand adding up to more than 100 % because the lutum
// (gravimetric or pipette) and the laser curve that silt and sand come from
// differ is a known method difference, not a misread value. CBC accepted it
// (2026-11-17), so it gets a small "*" and one footnote instead of the
// "implausible" warning. A sum above 100 % within the lab's own curve stays a
// warning.
export const METHOD_NOTE_PARAMETERS = ["Lutum (fractie < 2um)", "Lutumgehalte (% ds)"];

export function isMethodNote(warning) {
  return warning?.rule === "sum_exceeds" && Boolean(warning.related);
}

// The sample's method note (the warning itself, for its sum), or null.
export function getMethodNote(sample) {
  return (sample?.plausibility || []).find(isMethodNote) || null;
}

// The sample's warnings without the method note.
export function getPlausibilityWarnings(sample) {
  return (sample?.plausibility || []).filter((warning) => !isMethodNote(warning));
}

// parameter -> warnings, for one sample or for every member of an averaged one.
// Method notes are left out: they are a footnote, not a badge.
export function indexPlausibility(samples) {
  const index = new Map();
  (samples || []).forEach((sample) =>
    getPlausibilityWarnings(sample).forEach((warning) => {
      const key = String(warning.parameter ?? "");
      index.set(key, [...(index.get(key) || []), warning]);
    }),
  );
  return index;
}
