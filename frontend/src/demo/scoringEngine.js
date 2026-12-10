/**
 * Pure-JS port of pipeline/cbc_rules.py and backend/app/api/routes/analysis.py
 * for the browser-only static demo (VITE_DEMO_MODE=1).
 *
 * Keeps exact mathematical parity with Python run_cbc(), evaluate_flags(),
 * apply_norm_overrides(), distance-to-pass ranking, grain-size completeness,
 * and plausibility checks so visitors get live recalculation when editing
 * what-if norms, correcting values, or adding manual samples.
 */

export const NO_MIN = 0.0;
export const NO_MAX = 999999.0;

const DISTANCE_SIGN = {
  "Below Min": -1,
  "Above Max": 1,
  "Above Min": 1,
  "Below Max": -1,
};

function hasLimitMin(minVal) {
  return minVal != null && Number(minVal) > NO_MIN;
}

function hasLimitMax(maxVal) {
  return maxVal != null && Number(maxVal) < NO_MAX;
}

export function checkGrainSize(valuesMap) {
  const has = (key) => valuesMap[key] != null && Number.isFinite(Number(valuesMap[key]));
  const found = [];
  if (has("Lutum (fractie < 2um)") || has("Lutumgehalte (% ds)") || has("Minerale Delen < 2um")) {
    found.push("lutum");
  }
  if (has("Silt (2um < fractie < 63um)") || has("Siltgehalte (% ds)")) {
    found.push("silt");
  }
  if (has("Zand (63um < fractie < 2mm)") || has("Zandgehalte (% ds)")) {
    found.push("zand");
  }
  return {
    complete: found.length === 3,
    found,
  };
}

export function checkPlausibility(valuesMap) {
  const issues = [];
  const num = (key) => {
    const v = valuesMap[key];
    if (v == null) return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  };

  const ph = num("pH-waarde");
  if (ph != null) {
    if (ph < 2.0) issues.push({ parameter: "pH-waarde", value: ph, rule: "below_min", limit: 2.0, related: null, related_value: null });
    if (ph > 12.0) issues.push({ parameter: "pH-waarde", value: ph, rule: "above_max", limit: 12.0, related: null, related_value: null });
  }

  const pctParams = [
    "Gehalte organische stof",
    "Gloeiverlies",
    "Kalk (CaCO3)",
    "Lutumgehalte (% ds)",
    "Siltgehalte (% ds)",
    "Zandgehalte (% ds)",
  ];
  for (const param of pctParams) {
    const v = num(param);
    if (v != null) {
      if (v < 0) issues.push({ parameter: param, value: v, rule: "below_min", limit: 0, related: null, related_value: null });
      if (v > 100) issues.push({ parameter: param, value: v, rule: "above_max", limit: 100, related: null, related_value: null });
    }
  }

  const os = num("Gehalte organische stof");
  const gloei = num("Gloeiverlies");
  if (os != null && gloei != null && os > gloei + 2.0) {
    issues.push({
      parameter: "Gehalte organische stof",
      value: os,
      rule: "exceeds",
      limit: gloei,
      related: "Gloeiverlies",
      related_value: gloei,
    });
  }

  return issues;
}

/**
 * Evaluate a single sample against CBC rules + optional user norm overrides & corrections.
 *
 * @param {object} params
 * @param {string} params.sampleId
 * @param {string} params.displayName
 * @param {Record<string, number|null>} params.values  Canonical parameter -> numeric value
 * @param {object} params.rulesData  JSON exported by scripts/build_rules_db.py --export-demo-json
 * @param {Array<{target:string, parameter:string, min:number|null, max:number|null}>} [params.normOverrides]
 * @param {Record<string, {value:number}>} [params.corrections]
 */
export function evaluateSample({
  sampleId,
  displayName,
  values,
  rulesData,
  normOverrides = [],
  corrections = {},
}) {
  const effectiveValues = { ...values };
  const correctedSet = new Set();
  for (const [param, corr] of Object.entries(corrections || {})) {
    if (corr && corr.value != null && Number.isFinite(Number(corr.value))) {
      effectiveValues[param] = Number(corr.value);
      correctedSet.add(param);
    }
  }

  const overrideMap = new Map();
  for (const ov of normOverrides || []) {
    overrideMap.set(`${ov.target}::${ov.parameter}`, ov);
  }

  const scores = {};
  const coverage = {};
  const criteria = {};

  for (const target of rulesData.targets) {
    const rawRules = rulesData.criteria[target] || [];
    let targetScore = 0;
    let targetMax = 0;
    let targetTotal = 0;
    let presentCount = 0;
    let totalCount = 0;
    const critList = [];

    for (const rule of rawRules) {
      if (!rule.weight || rule.weight <= 0) continue;

      const ov = overrideMap.get(`${target}::${rule.parameter}`);
      const isOverridden = Boolean(ov);
      const lo = isOverridden ? (ov.min == null ? NO_MIN : Number(ov.min)) : Number(rule.min);
      const hi = isOverridden ? (ov.max == null ? NO_MAX : Number(ov.max)) : Number(rule.max);
      const hasMin = hasLimitMin(lo);
      const hasMax = hasLimitMax(hi);

      const defaultMin = hasLimitMin(rule.min) ? Number(rule.min) : null;
      const defaultMax = hasLimitMax(rule.max) ? Number(rule.max) : null;

      if (!hasMin && !hasMax) {
        critList.push({
          parameter: rule.parameter,
          value: null,
          unit: rule.unit,
          weight: rule.weight,
          min: null,
          max: null,
          passed: -1,
          spec_type: "none",
          distance_pct: null,
          distance_abs: null,
          basis: rule.basis,
          norm_text: rule.norm_text,
          source: rule.source,
          status: rule.status,
          weight_status: rule.weight_status,
          norm_overridden: isOverridden,
          default_min: isOverridden ? defaultMin : null,
          default_max: isOverridden ? defaultMax : null,
          corrected: correctedSet.has(rule.parameter),
        });
        continue;
      }

      targetTotal += rule.weight;
      totalCount += 1;

      const rawVal = effectiveValues[rule.parameter];
      const hasValue = rawVal != null && Number.isFinite(Number(rawVal)) && Number(rawVal) !== -1;
      const s = hasValue ? Number(rawVal) : null;

      if (!hasValue) {
        critList.push({
          parameter: rule.parameter,
          value: null,
          unit: rule.unit,
          weight: rule.weight,
          min: hasMin ? lo : null,
          max: hasMax ? hi : null,
          passed: -1,
          spec_type: hasMin && hasMax ? "range" : hasMin ? "min_only" : "max_only",
          distance_pct: null,
          distance_abs: null,
          basis: rule.basis,
          norm_text: rule.norm_text,
          source: rule.source,
          status: rule.status,
          weight_status: rule.weight_status,
          norm_overridden: isOverridden,
          default_min: isOverridden ? defaultMin : null,
          default_max: isOverridden ? defaultMax : null,
          corrected: false,
        });
        continue;
      }

      targetMax += rule.weight;
      presentCount += 1;

      let specType;
      let passed = 0;
      let distancePct = null;
      let distanceAbs = null;

      if (hasMin && hasMax) {
        specType = "range";
        const dLow = s - lo;
        const dHigh = hi - s;
        passed = s >= lo && s <= hi ? 1 : 0;
        distanceAbs = [dLow, dHigh];
        const specRange = hi - lo;
        const dLowPct = dLow < 0 ? (lo !== 0 ? (dLow / Math.abs(lo)) * 100 : dLow) : (specRange > 0 ? (dLow / specRange) * 100 : 0);
        const dHighPct = dHigh < 0 ? (hi !== 0 ? (dHigh / Math.abs(hi)) * 100 : dHigh) : (specRange > 0 ? (dHigh / specRange) * 100 : 0);
        distancePct = [dLowPct, dHighPct];
      } else if (hasMin) {
        specType = "min_only";
        const dLow = s - lo;
        passed = s >= lo ? 1 : 0;
        distanceAbs = dLow;
        distancePct = lo !== 0 ? (dLow / Math.abs(lo)) * 100 : dLow;
      } else {
        specType = "max_only";
        const dHigh = hi - s;
        passed = s <= hi ? 1 : 0;
        distanceAbs = dHigh;
        distancePct = hi !== 0 ? (dHigh / Math.abs(hi)) * 100 : dHigh;
      }

      if (passed === 1) {
        targetScore += rule.weight;
      }

      critList.push({
        parameter: rule.parameter,
        value: s,
        unit: rule.unit,
        weight: rule.weight,
        min: hasMin ? lo : null,
        max: hasMax ? hi : null,
        passed,
        spec_type: specType,
        distance_pct: distancePct,
        distance_abs: distanceAbs,
        basis: rule.basis,
        norm_text: rule.norm_text,
        source: rule.source,
        status: rule.status,
        weight_status: rule.weight_status,
        norm_overridden: isOverridden,
        default_min: isOverridden ? defaultMin : null,
        default_max: isOverridden ? defaultMax : null,
        corrected: correctedSet.has(rule.parameter),
      });
    }

    scores[target] = targetMax > 0 ? targetScore / targetMax : 0;
    coverage[target] = {
      fraction: targetTotal > 0 ? targetMax / targetTotal : 0,
      criteria_present: presentCount,
      criteria_total: totalCount,
    };
    criteria[target] = critList;
  }

  const flags = {};
  for (const f of rulesData.flags || []) {
    const rawVal = effectiveValues[f.parameter];
    const hasValue = rawVal != null && Number.isFinite(Number(rawVal)) && Number(rawVal) !== -1;
    const val = hasValue ? Number(rawVal) : null;
    const passed = val == null
      ? null
      : (f.min == null || val >= f.min) && (f.max == null || val <= f.max);
    flags[f.name] = {
      parameter: f.parameter,
      value: val,
      unit: f.unit,
      min: f.min ?? null,
      max: f.max ?? null,
      passed,
    };
  }

  return {
    sample_id: sampleId,
    display_name: displayName,
    scores,
    coverage,
    flags,
    criteria,
    grain_size: checkGrainSize(effectiveValues),
    plausibility: checkPlausibility(effectiveValues),
  };
}

function getDistanceToPass(distancePct, specType) {
  if (distancePct == null) return [null, null];
  if (Array.isArray(distancePct)) {
    const [lower, upper] = distancePct;
    if (lower < 0) return [lower, "Below Min"];
    if (upper < 0) return [upper, "Above Max"];
    if (Math.abs(lower) <= Math.abs(upper)) return [lower, "Above Min"];
    return [upper, "Below Max"];
  }
  if (distancePct < 0) {
    if (specType === "min_only") return [distancePct, "Below Min"];
    if (specType === "max_only") return [distancePct, "Above Max"];
    return [distancePct, "Below"];
  }
  if (specType === "min_only") return [distancePct, "Above Min"];
  if (specType === "max_only") return [distancePct, "Below Max"];
  return [distancePct, "Above"];
}

function signedDistance(distancePct, direction) {
  if (distancePct == null || !Number.isFinite(distancePct)) return null;
  const sign = DISTANCE_SIGN[direction] ?? (distancePct >= 0 ? 1 : -1);
  return sign * Math.abs(distancePct);
}

/**
 * Compute distance-to-pass chart data across selected evaluated samples for one target.
 * Matches backend/app/api/routes/analysis.py (/api/analysis/closest).
 */
export function computeDistanceAnalysis(sampleAnalyses, target) {
  const buckets = new Map();

  for (const sample of sampleAnalyses || []) {
    const critList = sample.criteria?.[target] || [];
    for (const c of critList) {
      if (c.passed === -1 || c.distance_pct == null) continue;
      const [dist, dir] = getDistanceToPass(c.distance_pct, c.spec_type);
      if (dist == null || !Number.isFinite(dist)) continue;
      const status = c.passed === 1 ? "Pass" : "Fail";
      const key = `${c.parameter}::${status}`;
      if (!buckets.has(key)) {
        buckets.set(key, {
          feature: c.parameter,
          status,
          distances: [],
          directions: [],
        });
      }
      const entry = buckets.get(key);
      entry.distances.push(dist);
      entry.directions.push(dir);
    }
  }

  const failing = [];
  const passing = [];

  for (const entry of buckets.values()) {
    const avgDist = entry.distances.reduce((a, b) => a + b, 0) / entry.distances.length;
    // Most frequent direction
    const dirCounts = new Map();
    for (const d of entry.directions) {
      dirCounts.set(d, (dirCounts.get(d) || 0) + 1);
    }
    const direction = [...dirCounts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || null;
    const signed = signedDistance(avgDist, direction);
    const out = {
      feature: entry.feature,
      status: entry.status,
      direction,
      count: entry.distances.length,
      distance_pct: Number((signed ?? avgDist).toFixed(2)),
      abs_distance_pct: Number(Math.abs(avgDist).toFixed(2)),
    };
    if (entry.status === "Fail") failing.push(out);
    else passing.push(out);
  }

  failing.sort((a, b) => b.abs_distance_pct - a.abs_distance_pct);
  passing.sort((a, b) => a.abs_distance_pct - b.abs_distance_pct);

  const features = [...failing, ...passing];
  const order = [...new Set(features.map((f) => f.feature))];

  return {
    target,
    order,
    features,
  };
}
