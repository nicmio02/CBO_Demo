import { useEffect, useMemo, useState } from "react";
import { Badge, DataTable, Log, PagesFor, fmt, matchGroup, matchTone } from "../ui.jsx";
import { Explain, useDocPicker } from "./common.jsx";

const GROUP_ORDER = ["alias", "ai", "derived / converted", "below threshold", "unmatched", "other", "skipped"];

export function DiagnosticTable({ rows, doc, sha, initialGroup = "" }) {
  const [group, setGroup] = useState(initialGroup);
  const counts = useMemo(() => {
    const c = {};
    for (const r of rows) c[matchGroup(r)] = (c[matchGroup(r)] || 0) + 1;
    return c;
  }, [rows]);
  // Decisions that produced or blocked a value first; the skip list last.
  const shown = useMemo(() => {
    const filtered = group ? rows.filter((r) => matchGroup(r) === group) : rows;
    return filtered
      .map((r, i) => [GROUP_ORDER.indexOf(matchGroup(r)), i, r])
      .sort((a, b) => a[0] - b[0] || a[1] - b[1])
      .map(([, , r]) => r);
  }, [rows, group]);
  return (
    <div>
      <div className="subtabs">
        <button className={`btn small ${group === "" ? "on" : ""}`} onClick={() => setGroup("")}>All {rows.length}</button>
        {GROUP_ORDER.filter((g) => counts[g]).map((g) => (
          <button key={g} className={`btn small ${group === g ? "on" : ""}`} onClick={() => setGroup(g)}>
            {g} {counts[g]}
          </button>
        ))}
      </div>
      <DataTable
        rows={shown}
        columns={[
          { key: "extracted_parameter", label: "Extracted parameter" },
          { key: "extracted_value", label: "Value", num: true },
          { key: "extracted_unit", label: "Unit" },
          { key: "canonical_parameter", label: "→ Canonical", render: (r) => r.canonical_parameter ? <strong>{r.canonical_parameter}</strong> : <span className="muted">—</span> },
          { key: "converted_value", label: "Converted", num: true, render: (r) => `${fmt(r.converted_value)} ${r.converted_unit || ""}` },
          { key: "confidence", label: "Conf.", num: true },
          { key: "status", label: "Status", render: (r) => <Badge tone={matchTone(r)}>{r.status}</Badge> },
          { key: "conversion_source", label: "How", render: (r) => r.conversion_source && r.conversion_source !== "none" ? <code>{r.conversion_source}</code> : <span className="muted">—</span> },
          { key: "calculation_detail", label: "Calculation", render: (r) => <span className="small">{r.calculation_detail || ""}</span> },
          ...(doc ? [{ key: "pages", label: "Found on", render: (r) => <PagesFor doc={doc} sha={sha} parameter={r.extracted_parameter} value={r.extracted_value} /> }] : []),
        ]}
      />
    </div>
  );
}

export function FinalValues({ values }) {
  const rows = Object.entries(values || {}).map(([parameter, value]) => ({ parameter, value }));
  return (
    <DataTable
      rows={rows}
      filter={false}
      rowClass={(r) => (r.value === null ? "muted" : "")}
      columns={[
        { key: "parameter", label: "Canonical parameter" },
        { key: "value", label: "Stored value", num: true, render: (r) => (r.value === null ? "NULL" : fmt(r.value)) },
      ]}
    />
  );
}

export default function Matching({ result, shaOf }) {
  const [doc, picker] = useDocPicker(result);
  const samples = doc?.samples || [];
  const [sampleId, setSampleId] = useState(samples[0]?.sample_id);
  useEffect(() => {
    if (!samples.some((s) => s.sample_id === sampleId)) setSampleId(samples[0]?.sample_id);
  }, [doc]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!doc) return <p className="muted">No documents.</p>;
  const sha = shaOf[doc.document_id];
  const sample = samples.find((s) => s.sample_id === sampleId);
  const unknownNames = doc.ai_check?.unknown_names || [];

  return (
    <div>
      {picker}
      <div className="card">
        <h2>Matching: {doc.filename}</h2>
        <Explain>
          <code>pipeline/matcher.py · match_parameters</code> maps each lab label to one of the canonical
          parameters that scoring uses. It tries the alias table in <code>matcher_config.py</code>{" "}
          first, then Gemini. It then converts units, removes duplicates by priority, converts grain
          size between the dry-solids (DS) and mineral-parts (MD) bases, and derives values the lab
          didn't report (Gloeiverlies, Mineralen delen, C/N, fractions from cumulative curves). A
          value needs confidence ≥ {result.settings.min_confidence} to count.
          The result is one value per canonical parameter, stored in <code>scored_parameters</code>.
        </Explain>
        {samples.length === 0 && <p className="muted">No samples were extracted, so nothing was matched.</p>}
        {unknownNames.length > 0 && (
          <details>
            <summary>Names the alias table doesn't know ({unknownNames.length})</summary>
            <Explain>
              These are reported as <code>no_match</code> and not scored. No AI matches them: add a
              name to <code>data/rules/</code> to have it matched. With the AI check on, Gemini's
              suggestions show on the live site's Admin → AI checks tab.
            </Explain>
            <p className="small">{unknownNames.join(", ")}</p>
          </details>
        )}
      </div>

      {samples.length > 0 && (
        <div className="card">
          <div className="subtabs">
            {samples.map((s) => (
              <button key={s.sample_id} className={`btn small ${s.sample_id === sampleId ? "on" : ""}`}
                      onClick={() => setSampleId(s.sample_id)}>
                {s.sample_id} <span className="muted">· {s.matched_count}</span>
              </button>
            ))}
          </div>
          {sample && (
            <>
              <div className="row small muted" style={{ marginBottom: 8 }}>
                {sample.input_rows.length} input rows → {sample.matched_count} canonical values ·
                route <code>{sample.route}</code> · {sample.duration_ms} ms
                {sample.conversion_sources.length > 0 && <> · sources {sample.conversion_sources.map((s) => <Badge key={s}>{s}</Badge>)}</>}
              </div>
              {sample.error && <div className="notice bad">Matching failed: {sample.error}</div>}
              <h3>Every decision</h3>
              <DiagnosticTable rows={sample.diagnostic} doc={doc} sha={sha} />
              <h3>Matcher's explanation</h3>
              <Explain>The matcher logs each conversion and derivation as it makes it.</Explain>
              <Log lines={sample.log} />
              <h3>Stored values ({sample.matched_count} of {Object.keys(sample.values).length})</h3>
              <FinalValues values={sample.values} />
            </>
          )}
        </div>
      )}
    </div>
  );
}
