import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

import { evaluateSample, computeDistanceAnalysis } from "../src/demo/scoringEngine.js";

const __dirname = dirname(fileURLToPath(import.meta.url));
const rulesData = JSON.parse(
  readFileSync(resolve(__dirname, "../src/demo/demoRules.json"), "utf8"),
);

const SAMPLE_VALUES = {
  "Lutumgehalte (% ds)": 4.8,
  "Siltgehalte (% ds)": 14.5,
  "Zandgehalte (% ds)": 70.9,
  "Leemfractie lutum+silt (% ds)": 19.3,
  "Gehalte organische stof": 7.3,
  "Organische stof + lutum (% ds)": 12.1,
  "Gloeiverlies": 7.8,
  "Kalk (CaCO3)": 1.1,
  "Gehalte organische koolstof (TOC)": 3.8,
  "Grof materiaal (fractie)": 0.8,
  "pH-waarde": 6.4,
  "Korrelverdeling (M50)": 185,
  "Korrelverdeling (D60/D10)": 4.2,
  "Fosfor voorraad": 480,
  "Fosfor beschikbaar": 0.5,
  "Stikstof totaal (N-Kjeldahl)": 1650,
  "Ammonium totaal": 24,
  "Stikstof levering": 65,
  "C/N verhouding": 24.6,
  "Zwavel totaal": 0.042,
  "Zwavel beschikbaar": 18.5,
  "CEC": 85,
  "CEC bezetting totaal": 96,
  "CEC bezetting calcium": 84,
  "CEC bezetting kalium": 2.5,
  "CEC bezetting magnesium": 9,
  "Kalium totaal": 320.3,
  "Magnesium totaal": 172.5,
  "Calcium beschikbaar": 0.65,
  "Natrium beschikbaar": 125,
  "Zink beschikbaar": 8200,
  "Koper beschikbaar": 140,
  "Minerale Delen < 2um": 5.2,
  "Minerale Delen < 16um": 13.5,
  "Minerale Delen < 63um": 21.5,
  "Minerale Delen < 250um": 68.0,
};

test("evaluateSample scores all 15 targets and evaluates Zandafscheiding flag", () => {
  const result = evaluateSample({
    sampleId: "demo-1",
    displayName: "BW-02-S1",
    values: SAMPLE_VALUES,
    rulesData,
  });

  assert.equal(Object.keys(result.scores).length, 15);
  assert.equal(result.scores["Bomengrond"], 1.0);
  assert.equal(result.scores["Ophoogzand"], 1.0);
  assert.equal(result.flags["Zandafscheiding haalbaar"].passed, true);
  assert.equal(result.grain_size.complete, true);
  assert.equal(result.plausibility.length, 0);
});

test("norm overrides recalculate target score and flag overridden criterion", () => {
  const baseline = evaluateSample({
    sampleId: "demo-1",
    displayName: "BW-02-S1",
    values: SAMPLE_VALUES,
    rulesData,
  });
  assert.equal(baseline.scores["Bomengrond"], 1.0);

  // Tighten Bomengrond pH-waarde upper limit below 6.4 -> should now fail that criterion
  const overridden = evaluateSample({
    sampleId: "demo-1",
    displayName: "BW-02-S1",
    values: SAMPLE_VALUES,
    rulesData,
    normOverrides: [{ target: "Bomengrond", parameter: "pH-waarde", min: 4.8, max: 6.0 }],
  });
  assert.ok(overridden.scores["Bomengrond"] < 1.0);
  const phCrit = overridden.criteria["Bomengrond"].find((c) => c.parameter === "pH-waarde");
  assert.equal(phCrit.norm_overridden, true);
  assert.equal(phCrit.passed, 0);
  assert.equal(phCrit.default_max, 7.0);
});

test("value corrections rescore immediately and computeDistanceAnalysis ranks failures first", () => {
  const res = evaluateSample({
    sampleId: "demo-1",
    displayName: "BW-02-S1",
    values: SAMPLE_VALUES,
    rulesData,
    corrections: { "pH-waarde": { value: 8.5 } },
  });
  const phCrit = res.criteria["Bomengrond"].find((c) => c.parameter === "pH-waarde");
  assert.equal(phCrit.corrected, true);
  assert.equal(phCrit.passed, 0);

  const dist = computeDistanceAnalysis([res], "Bomengrond");
  assert.equal(dist.target, "Bomengrond");
  assert.ok(dist.features.length > 0);
  assert.equal(dist.features[0].status, "Fail");
  assert.equal(dist.features[0].feature, "pH-waarde");
});
