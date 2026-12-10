import { useEffect, useMemo, useState } from "react";
import { Badge, DataTable, PagesFor, fmt, matchTone, pct } from "../ui.jsx";
import { Explain } from "./common.jsx";

const LOWER_SENTINEL = 0;
const UPPER_SENTINEL = 999999;

function limit(value, sentinel) {
  if (value === null || value === undefined) return "—";
  if (sentinel === "min" && value <= LOWER_SENTINEL) return "—";
  if (sentinel === "max" && value >= UPPER_SENTINEL) return "—";
  return fmt(value);
}

function passBadge(passed) {
  if (passed === 1) return <Badge tone="ok">pass</Badge>;
  if (passed === 0) return <Badge tone="bad">fail</Badge>;
  return <Badge>no value</Badge>;
}

// Where a final value came from: which document's matching produced it, the
// diagnostic rows that landed on it, and the raw rows behind those.
function traceValue(result, sample, parameter) {
  const documentId = sample.value_source?.[parameter];
  const doc = result.documents.find((d) => d.document_id === documentId);
  let origin = null;
  let diagnostic = [];
  if (sample.kind === "merged") {
    const pairing = result.merge.pairings.find((p) => p.sample_id === sample.sample_id);
    origin = pairing ? `merged pair (Case ${pairing.case}), matched on approval` : "merged pair";
    diagnostic = pairing?.match?.diagnostic || [];
  } else {
    const orphan = result.merge.orphan_supplements.find(
      (o) => o.sample_id === sample.sample_id && o.document_id === documentId && o.rescore,
    );
    if (orphan) {
      origin = "orphan supplement, rescored with mapped grain size";
      diagnostic = orphan.rescore.diagnostic;
    } else {
      origin = "document upload";
      diagnostic = doc?.samples.find((s) => s.sample_id === sample.sample_id)?.diagnostic || [];
    }
  }
  const rows = diagnostic.filter((d) => d.canonical_parameter === parameter);
  return { doc, documentId, origin, rows };
}

function Trace({ result, sample, parameter, shaOf }) {
  const { doc, origin, rows } = traceValue(result, sample, parameter);
  const value = sample.input[parameter];
  const nameOf = Object.fromEntries(result.documents.map((d) => [d.document_id, d.filename]));
  return (
    <div className="card">
      <h2>Where "{parameter}" = {fmt(value)} came from</h2>
      <div className="chain">
        <div className="link">
          <div className="k">Scored value</div>
          {value === null || value === undefined ? "No value: the target skips this criterion (see coverage)." : `${fmt(value)} ${sample.criteriaUnits?.[parameter] || ""}`}
        </div>
        <div className="link">
          <div className="k">Written by</div>
          {doc ? nameOf[doc.document_id] : "—"} · {origin}
          {sample.documents.length > 1 && <span className="muted"> · this sample id has values from {sample.documents.length} documents; the latest write wins per parameter</span>}
        </div>
        <div className="link">
          <div className="k">Matcher rows that landed on this canonical ({rows.length})</div>
          {rows.length === 0 ? (
            <span className="muted">None: no extracted row matched this parameter.</span>
          ) : (
            <table>
              <thead><tr><th>Extracted parameter</th><th>Value</th><th>Status</th><th>How</th><th>Calculation</th><th>Found on</th></tr></thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i}>
                    <td>{r.extracted_parameter}</td>
                    <td>{fmt(r.extracted_value)} {r.extracted_unit} → {fmt(r.converted_value)} {r.converted_unit}</td>
                    <td><Badge tone={matchTone(r)}>{r.status}</Badge></td>
                    <td><code>{r.conversion_source}</code></td>
                    <td className="small">{r.calculation_detail}</td>
                    <td>
                      {doc && sample.kind !== "merged"
                        ? <PagesFor doc={doc} sha={shaOf[doc.document_id]} parameter={r.extracted_parameter} value={r.extracted_value} />
                        : result.documents.map((d) => <PagesFor key={d.document_id} doc={d} sha={shaOf[d.document_id]} parameter={r.extracted_parameter} value={r.extracted_value} />)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}

export default function Scoring({ result, shaOf }) {
  const samples = result.samples;
  const [sampleId, setSampleId] = useState(samples[0]?.sample_id + "|" + samples[0]?.kind);
  const [target, setTarget] = useState(null);
  const [parameter, setParameter] = useState(null);
  useEffect(() => { setParameter(null); }, [sampleId, target]);

  const sample = samples.find((s) => `${s.sample_id}|${s.kind}` === sampleId) || samples[0];
  const targets = useMemo(() => {
    if (!sample) return [];
    return Object.entries(sample.scores).map(([name, score]) => ({
      name, score, ...(sample.coverage[name] || {}),
    })).sort((a, b) => b.score * b.fraction - a.score * a.fraction);
  }, [sample]);
  if (!sample) return <div className="card"><p className="muted">No sample has scored values.</p></div>;
  const criteria = target ? sample.criteria[target] || [] : [];

  return (
    <div>
      <div className="card">
        <h2>Scoring</h2>
        <Explain>
          <code>pipeline/cbc_rules.py · run_cbc</code> checks each sample against every target's
          criteria in <code>{result.settings.rules_db}</code>: a weighted min/max per parameter. The score
          is the passed weight divided by the weight of the criteria <em>the sample has a value for</em>.
          Missing criteria are left out rather than failed, so a high score can rest on very little:
          always read it together with coverage. These are the samples the live analysis page would
          list, with values combined per sample id the way <code>load_sample_scores</code> combines them.
        </Explain>
        <DataTable
          rows={samples}
          rowKey={(s) => `${s.sample_id}|${s.kind}`}
          selectedKey={sampleId}
          onRowClick={(s) => { setSampleId(`${s.sample_id}|${s.kind}`); setTarget(null); }}
          columns={[
            { key: "display_name", label: "Sample" },
            { key: "kind", label: "Kind", render: (s) => s.kind === "merged" ? <Badge tone="accent">merged</Badge> : <Badge>document</Badge> },
            { key: "merge_status", label: "Merge status", render: (s) => <>{s.merge_status}{s.listed === false ? <Badge title="An approved merge replaces it; the live analysis page does not list it">hidden: merged</Badge> : s.part_of_pairing && s.kind !== "merged" ? <Badge tone="warn" title="Its values also went into a merged sample; the live site still lists it">also merged</Badge> : null}</> },
            { key: "documents", label: "Values from", render: (s) => s.documents.length > 1 ? <Badge tone="warn">{s.documents.length} PDFs</Badge> : `${s.documents.length} PDF` },
            { key: "n", label: "Values", num: true, render: (s) => Object.values(s.input).filter((v) => v !== null && v !== undefined).length },
          ]}
        />
      </div>

      <div className="card">
        <h2>{sample.display_name} <span className="muted small mono">{sample.sample_id}</span></h2>
        <DataTable
          rows={targets}
          rowKey={(t) => t.name}
          selectedKey={target}
          onRowClick={(t) => setTarget(t.name)}
          filter={false}
          columns={[
            { key: "name", label: "Target" },
            { key: "score", label: "Score", num: true, render: (t) => pct(t.score) },
            { key: "fraction", label: "Coverage (weight)", num: true, render: (t) => (
              <span style={{ color: t.fraction < 0.5 ? "var(--warn)" : undefined }}>{pct(t.fraction)}</span>
            ) },
            { key: "criteria", label: "Criteria with a value", num: true, render: (t) => `${t.criteria_present} / ${t.criteria_total}` },
          ]}
        />
        {Object.keys(sample.flags || {}).length > 0 && (
          <>
            <Explain>
              Flags from the rules database's <code>FLAG</code> table
              (<code>pipeline/cbc_rules.py · evaluate_flags</code>): per-sample checks shown next to
              the target scores, not part of them.
            </Explain>
            <DataTable
              rows={Object.entries(sample.flags).map(([name, f]) => ({ name, ...f }))}
              rowKey={(f) => f.name}
              filter={false}
              columns={[
                { key: "name", label: "Flag" },
                { key: "parameter", label: "Parameter" },
                { key: "value", label: "Value", num: true, render: (f) => (f.value === null || f.value === undefined ? <span className="muted">—</span> : `${fmt(f.value)} ${f.unit || ""}`) },
                { key: "min", label: "Min", num: true, render: (f) => f.min ?? "—" },
                { key: "max", label: "Max", num: true, render: (f) => f.max ?? "—" },
                { key: "passed", label: "Result", render: (f) => passBadge(f.passed === null || f.passed === undefined ? -1 : f.passed ? 1 : 0) },
              ]}
            />
          </>
        )}
      </div>

      {target && (
        <div className="card">
          <h2>{target}: criteria</h2>
          <Explain>Click a parameter to trace its value back to the PDF.</Explain>
          <DataTable
            rows={criteria}
            rowKey={(c) => c.parameter}
            selectedKey={parameter}
            onRowClick={(c) => setParameter(c.parameter)}
            filter={false}
            columns={[
              { key: "parameter", label: "Parameter" },
              { key: "value", label: "Value", num: true, render: (c) => (c.value === null || c.value === undefined ? <span className="muted">—</span> : `${fmt(c.value)} ${c.unit || ""}`) },
              { key: "min", label: "Min", num: true, render: (c) => limit(c.min, "min") },
              { key: "max", label: "Max", num: true, render: (c) => limit(c.max, "max") },
              { key: "weight", label: "Weight", num: true },
              { key: "passed", label: "Result", render: (c) => passBadge(c.passed) },
              { key: "distance_pct", label: "Distance %", num: true, render: (c) => fmt(c.distance_pct, 1) },
            ]}
          />
        </div>
      )}

      {parameter && (
        <Trace result={result} sample={{ ...sample, criteriaUnits: Object.fromEntries(criteria.map((c) => [c.parameter, c.unit])) }}
               parameter={parameter} shaOf={shaOf} />
      )}
    </div>
  );
}
