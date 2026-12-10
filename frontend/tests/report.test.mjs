// Checks for the report's detailed sections in src/report/sections.js.
//
//     node --test frontend/tests/
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

// src/ imports relative modules without an extension ("./i18n"), as Vite
// allows; resolve them to .js the same way.
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith(".") && !/\.[cm]?jsx?$/.test(specifier)) {
      try {
        return nextResolve(`${specifier}.js`, context);
      } catch {
        // Not a .js module: resolve as written.
      }
    }
    return nextResolve(specifier, context);
  },
});

const { createTranslator } = await import("../src/i18n.js");
const { buildCriteriaPerUse, buildMeasuredValuesMatrix, buildMethodFootnote, buildNotes, buildOverviewMatrix } = await import(
  "../src/report/sections.js"
);

const t = createTranslator("en");
const coverage = (present, total, fraction) => ({ criteria_present: present, criteria_total: total, fraction });

function sample(id, extra = {}) {
  return {
    sample_id: id,
    display_name: id,
    scores: {},
    coverage: {},
    scored_parameters: [],
    ...extra,
  };
}

const countMatches = (html, pattern) => (html.match(pattern) || []).length;

test("measured values: one row per parameter across samples, – for gaps", () => {
  const samples = [
    sample("MV01", {
      scored_parameters: [
        { parameter: "Lutum", value: 15, unit: "% DS", document_title: "WBO_1.pdf" },
        { parameter: "pH", value: 7.1, unit: "", document_title: "WBO_1.pdf" },
      ],
    }),
    sample("MV02", {
      scored_parameters: [{ parameter: "Lutum", value: 19, unit: "% DS", document_title: "WBO_2.pdf" }],
    }),
  ];
  const html = buildMeasuredValuesMatrix({ samples, language: "en", t });
  assert.equal(countMatches(html, /<table/g), 1);
  assert.equal(countMatches(html, /<tr><th scope="row">/g), 2);
  assert.match(html, /<td class="num muted">–<\/td>/);
  assert.match(html, /MV01: WBO_1\.pdf · MV02: WBO_2\.pdf/);
});

test("measured values: five samples per table", () => {
  const samples = Array.from({ length: 7 }, (_, index) =>
    sample(`MV${index}`, { scored_parameters: [{ parameter: "Lutum", value: index, unit: "% DS" }] }),
  );
  assert.equal(countMatches(buildMeasuredValuesMatrix({ samples, language: "en", t }), /<table/g), 2);
});

test("measured values: a parameter no sample in a table has is left out of it", () => {
  const samples = Array.from({ length: 6 }, (_, index) =>
    sample(`MV${index}`, {
      scored_parameters: [
        { parameter: "Lutum", value: index, unit: "% DS" },
        ...(index === 5 ? [{ parameter: "Zink", value: 40, unit: "mg/kg" }] : []),
      ],
    }),
  );
  const [first, second] = buildMeasuredValuesMatrix({ samples, language: "en", t }).split("</table>");
  assert.doesNotMatch(first, /Zink/);
  assert.match(second, /Zink/);
});

test("measured values: nothing measured gives no section", () => {
  assert.equal(buildMeasuredValuesMatrix({ samples: [sample("MV01")], language: "en", t }), "");
});

test("criteria: only the picked uses, one block per sample", () => {
  const scored = {
    scores: { Bakstenen: 0.5, Ophoogzand: 1 },
    coverage: { Bakstenen: coverage(5, 5, 1), Ophoogzand: coverage(3, 3, 1) },
  };
  const samples = [sample("MV01", scored), sample("MV02", scored)];
  const html = buildCriteriaPerUse({
    samples,
    uses: ["Bakstenen"],
    targetNames: ["Bakstenen", "Ophoogzand"],
    language: "en",
    t,
  });
  assert.equal(countMatches(html, /report-target-block/g), 2);
  assert.doesNotMatch(html, /Ophoogzand/);
});

test("criteria: without picked uses, each sample's best use", () => {
  const samples = [
    sample("MV01", { scores: { A: 0.9, B: 0.2 }, coverage: { A: coverage(2, 2, 1), B: coverage(2, 2, 1) } }),
    sample("MV02", { scores: { A: 0.1, B: 0.8 }, coverage: { A: coverage(2, 2, 1), B: coverage(2, 2, 1) } }),
  ];
  const html = buildCriteriaPerUse({ samples, uses: [], targetNames: ["A", "B"], language: "en", t });
  assert.match(html, /MV01 · A/);
  assert.match(html, /MV02 · B/);
  assert.equal(countMatches(html, /report-target-block/g), 2);
});

test("notes: empty when nothing needs checking", () => {
  const samples = [sample("MV01", { grain_size: { complete: true, found: ["lutum", "silt", "zand"] } })];
  assert.equal(buildNotes({ samples, targetNames: [], language: "en", t }), "");
});

test("notes: one line per affected sample, short wording", () => {
  const samples = [
    sample("MV01", {
      grain_size: { complete: false, found: ["lutum"] },
      plausibility: [{ rule: "sum_exceeds", parameter: "Lutum", value: 109 }],
      scores: { Bakstenen: 1 },
      coverage: { Bakstenen: coverage(1, 5, 0.2) },
    }),
    sample("MV02", { grain_size: { complete: true, found: ["lutum", "silt", "zand"] } }),
  ];
  const html = buildNotes({ samples, targetNames: ["Bakstenen"], language: "en", t });
  assert.equal(countMatches(html, /<li>/g), 1);
  assert.match(html, /Grain-size data incomplete \(only lutum\)/);
  assert.match(html, /Lutum \+ silt \+ sand = 109 %/);
  assert.match(html, /Bakstenen rests on few criteria \(1\/5\)/);
});

// Lutum (gravimetric) + silt and sand (laser) above 100 %: CBC specification accepts the
// method difference (2026-11-17), so it is a "*" with one footnote, not a note.
test("method note: a star on the sample and its lutum, one footnote, no note line", () => {
  const methodNote = { rule: "sum_exceeds", parameter: "Lutum (fractie < 2um)", value: 113,
                       related: "Minerale Delen < 2um", related_value: 12.6 };
  const samples = [
    sample("MV01", {
      plausibility: [methodNote],
      scores: { A: 0.5 },
      coverage: { A: coverage(1, 1, 1) },
      scored_parameters: [
        { parameter: "Lutum (fractie < 2um)", value: 19.4, unit: "% MD" },
        { parameter: "pH-waarde", value: 7.4, unit: "" },
      ],
    }),
    sample("MV02", { scores: { A: 0.4 }, coverage: { A: coverage(1, 1, 1) } }),
  ];
  const star = /<sup class="method-star">\*<\/sup>/g;
  assert.equal(countMatches(buildOverviewMatrix({ samples, targetNames: ["A"], language: "en", t }), star), 1);
  // the MV01 header and its lutum value, not pH
  assert.equal(countMatches(buildMeasuredValuesMatrix({ samples, language: "en", t }), star), 2);
  assert.match(buildMethodFootnote({ samples, t }), /^<p[^>]*>\* Lutum, silt and sand add up to more than 100 % here\./);
  assert.equal(buildMethodFootnote({ samples: [samples[1]], t }), "");
  assert.equal(buildNotes({ samples, targetNames: ["A"], language: "en", t }), "");
});
