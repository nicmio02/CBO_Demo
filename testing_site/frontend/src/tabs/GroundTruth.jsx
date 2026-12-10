import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { Badge, PagesFor, fmt } from "../ui.jsx";
import { Explain, useDocPicker } from "./common.jsx";

// Mirrors testing_site/server/grading.py scored_canonical
const NOT_SCORED = ["no_match", "skipped_known_irrelevant", "llm_unavailable", "value_parse_error", "low_confidence", "unknown_raw_"];
export function scoredCanonical(row) {
  const status = String(row.status || "");
  if (NOT_SCORED.some((s) => status.startsWith(s))) return null;
  return row.canonical_parameter || null;
}

const clone = (x) => JSON.parse(JSON.stringify(x));

export default function GroundTruth({ result, shaOf, session }) {
  const [doc, picker] = useDocPicker(result);
  const sha = doc ? shaOf[doc.document_id] : null;
  const [truth, setTruth] = useState(null);
  const [saved, setSaved] = useState(null);
  const [error, setError] = useState(null);
  const [sample, setSample] = useState("");
  const [query, setQuery] = useState("");
  const [section, setSection] = useState("extraction");
  const [canonicals, setCanonicals] = useState([]);

  useEffect(() => {
    api.canonicals().then((c) => setCanonicals(c.all)).catch(() => {});
  }, []);
  useEffect(() => {
    if (!sha) return;
    setTruth(null);
    api.groundTruth(sha, doc.filename).then((t) => { setTruth(clone(t)); setSaved(t); }).catch((e) => setError(e.message));
  }, [sha]); // eslint-disable-line react-hooks/exhaustive-deps

  const dirty = truth && saved && JSON.stringify(truth) !== JSON.stringify(saved);
  const rows = useMemo(() => (doc?.stored_rows || []).filter((r) => !r.parameter.startsWith("__")), [doc]);
  const samples = useMemo(() => [...new Set(rows.map((r) => r.sample_id))], [rows]);

  if (!doc) return <p className="muted">No documents.</p>;
  if (!truth) return <p className="muted">{error || "Loading ground truth…"}</p>;

  const entry = (s, p) => truth.extraction?.[s]?.[p];
  const setEntry = (s, p, value) => {
    const next = clone(truth);
    next.extraction = next.extraction || {};
    next.extraction[s] = next.extraction[s] || {};
    if (value === null) delete next.extraction[s][p];
    else next.extraction[s][p] = value;
    if (!Object.keys(next.extraction[s]).length) delete next.extraction[s];
    setTruth(next);
  };

  // Rows reviewed as present that this run no longer extracts
  const gone = Object.entries(truth.extraction || {}).flatMap(([s, params]) =>
    Object.entries(params).filter(([p, e]) => e.status !== "absent" && !rows.some((r) => r.sample_id === s && r.parameter === p))
      .map(([p, e]) => ({ sample_id: s, parameter: p, value: null, unit: null, gone: true, expected: e })));

  const visible = [...rows, ...gone].filter((r) =>
    (!sample || r.sample_id === sample) &&
    (!query || `${r.parameter} ${r.value}`.toLowerCase().includes(query.toLowerCase())));

  const reviewed = rows.filter((r) => entry(r.sample_id, r.parameter)).length;

  const save = async () => {
    try {
      setError(null);
      const stored = await api.saveGroundTruth(sha, { ...truth, filename: doc.filename });
      setTruth(clone(stored));
      setSaved(stored);
    } catch (e) {
      setError(e.message);
    }
  };

  const markVisibleCorrect = () => {
    const next = clone(truth);
    next.extraction = next.extraction || {};
    for (const r of visible) {
      if (r.gone || entry(r.sample_id, r.parameter)) continue;
      next.extraction[r.sample_id] = next.extraction[r.sample_id] || {};
      next.extraction[r.sample_id][r.parameter] = { value: r.value, unit: r.unit, status: "correct" };
    }
    setTruth(next);
  };

  return (
    <div>
      {picker}
      <div className="card">
        <h2>Ground truth: {doc.filename}</h2>
        <Explain>
          Check the extraction against the PDF once, and every later run of this exact file (matched
          by its SHA-256, in any session) is graded against your answers on the Accuracy tab.
          Mark a row <strong>✓</strong> if it is right, <strong>✎</strong> to enter the correct value, or{" "}
          <strong> ✗</strong> if it should not have been extracted. Add values the extractor missed.
          Rows you don't review aren't graded. The file is saved to{" "}
          <code> testing_site/ground_truth/</code>; it holds client data, so it is gitignored.
        </Explain>
        <div className="row">
          <label className="small">Reviewed by{" "}
            <input value={truth.reviewed_by || ""} onChange={(e) => setTruth({ ...truth, reviewed_by: e.target.value })} style={{ width: 160 }} />
          </label>
          <span className="small muted">
            {reviewed} of {rows.length} rows reviewed · {truth.missing?.length || 0} missed values added ·{" "}
            {Object.keys(truth.matching || {}).length} match expectations
            {truth.updated ? ` · saved ${truth.updated.replace("T", " ").slice(0, 16)}` : " · not saved yet"}
          </span>
          <span className="grow" />
          {dirty && <Badge tone="warn">unsaved changes</Badge>}
          <button className="btn primary" disabled={!dirty} onClick={save}>Save ground truth</button>
        </div>
        {error && <div className="notice bad" style={{ marginTop: 8 }}>{error}</div>}
      </div>

      <div className="subtabs">
        <button className={`btn small ${section === "extraction" ? "on" : ""}`} onClick={() => setSection("extraction")}>Extracted values</button>
        <button className={`btn small ${section === "missing" ? "on" : ""}`} onClick={() => setSection("missing")}>Missed values ({truth.missing?.length || 0})</button>
        <button className={`btn small ${section === "matching" ? "on" : ""}`} onClick={() => setSection("matching")}>Expected matches ({Object.keys(truth.matching || {}).length})</button>
      </div>

      {section === "extraction" && (
        <div className="card">
          <div className="row" style={{ marginBottom: 8 }}>
            <select value={sample} onChange={(e) => setSample(e.target.value)}>
              <option value="">All {samples.length} samples</option>
              {samples.map((s) => <option key={s}>{s}</option>)}
            </select>
            <input placeholder="Filter parameter or value…" value={query} onChange={(e) => setQuery(e.target.value)} style={{ width: 240 }} />
            <span className="muted small">{visible.length} rows</span>
            <span className="grow" />
            <button className="btn small" onClick={markVisibleCorrect} title="Only rows you haven't reviewed yet">Mark visible unreviewed rows ✓</button>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Sample</th><th>Parameter</th><th className="num">Extracted</th><th>Unit</th><th>Found on</th><th>Review</th><th>Expected</th></tr>
              </thead>
              <tbody>
                {visible.slice(0, 600).map((r) => {
                  const e = entry(r.sample_id, r.parameter);
                  return (
                    <tr key={`${r.sample_id}|${r.parameter}`}>
                      <td>{r.sample_id}</td>
                      <td>{r.parameter}{r.gone && <> <Badge tone="bad">no longer extracted</Badge></>}</td>
                      <td className="num">{fmt(r.value)}</td>
                      <td>{r.unit}</td>
                      <td><PagesFor doc={doc} sha={sha} parameter={r.parameter} value={r.value ?? e?.value} /></td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        <button className={`btn small ${e?.status === "correct" ? "on" : ""}`} title="Correct" disabled={r.gone}
                                onClick={() => setEntry(r.sample_id, r.parameter, { value: r.value, unit: r.unit, status: "correct" })}>✓</button>{" "}
                        <button className={`btn small ${e?.status === "corrected" ? "on" : ""}`} title="Enter the correct value"
                                onClick={() => setEntry(r.sample_id, r.parameter, { value: e?.value ?? r.value, unit: e?.unit ?? r.unit, status: "corrected" })}>✎</button>{" "}
                        <button className={`btn small ${e?.status === "absent" ? "on" : ""}`} title="Should not have been extracted" disabled={r.gone}
                                onClick={() => setEntry(r.sample_id, r.parameter, { value: null, unit: null, status: "absent" })}>✗</button>{" "}
                        {e && <button className="btn small" title="Clear review" onClick={() => setEntry(r.sample_id, r.parameter, null)}>↺</button>}
                      </td>
                      <td>
                        {e?.status === "corrected" ? (
                          <span className="row">
                            <input value={e.value ?? ""} style={{ width: 90 }} onChange={(ev) => setEntry(r.sample_id, r.parameter, { ...e, value: ev.target.value })} />
                            <input value={e.unit ?? ""} style={{ width: 80 }} placeholder="unit" onChange={(ev) => setEntry(r.sample_id, r.parameter, { ...e, unit: ev.target.value })} />
                          </span>
                        ) : e?.status === "correct" ? (
                          String(e.value) === String(r.value) ? <span className="muted">as extracted</span> : <Badge tone="bad">{e.value} {e.unit} (reviewed earlier)</Badge>
                        ) : e?.status === "absent" ? <span className="muted">should not exist</span> : r.gone ? `${r.expected.value} ${r.expected.unit || ""}` : ""}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {visible.length > 600 && <p className="muted small">Showing 600 of {visible.length}; filter by sample to see the rest.</p>}
        </div>
      )}

      {section === "missing" && <MissingValues truth={truth} setTruth={setTruth} samples={samples} doc={doc} sha={sha} />}
      {section === "matching" && <ExpectedMatches truth={truth} setTruth={setTruth} doc={doc} canonicals={canonicals} />}
    </div>
  );
}

function MissingValues({ truth, setTruth, samples, doc, sha }) {
  const [draft, setDraft] = useState({ sample_id: samples[0] || "", parameter: "", value: "", unit: "" });
  const missing = truth.missing || [];
  const add = () => {
    if (!draft.sample_id || !draft.parameter) return;
    setTruth({ ...truth, missing: [...missing, { ...draft }] });
    setDraft({ ...draft, parameter: "", value: "", unit: "" });
  };
  return (
    <div className="card">
      <Explain>
        Values that are in the PDF but that the extractor did not produce. Use the lab's label, as it
        would appear in the extraction. Grading counts each as missed until a run extracts it.
      </Explain>
      <div className="row" style={{ marginBottom: 10 }}>
        <input list="gt-samples" placeholder="Sample id" value={draft.sample_id} onChange={(e) => setDraft({ ...draft, sample_id: e.target.value })} style={{ width: 150 }} />
        <datalist id="gt-samples">{samples.map((s) => <option key={s} value={s} />)}</datalist>
        <input placeholder="Parameter (lab label)" value={draft.parameter} onChange={(e) => setDraft({ ...draft, parameter: e.target.value })} style={{ width: 260 }} />
        <input placeholder="Value" value={draft.value} onChange={(e) => setDraft({ ...draft, value: e.target.value })} style={{ width: 90 }} />
        <input placeholder="Unit" value={draft.unit} onChange={(e) => setDraft({ ...draft, unit: e.target.value })} style={{ width: 90 }} />
        <button className="btn" onClick={add}>Add</button>
      </div>
      {missing.length === 0 ? <p className="muted small">None added.</p> : (
        <table>
          <thead><tr><th>Sample</th><th>Parameter</th><th>Value</th><th>Unit</th><th>Found on</th><th /></tr></thead>
          <tbody>
            {missing.map((m, i) => (
              <tr key={i}>
                <td>{m.sample_id}</td><td>{m.parameter}</td><td>{m.value}</td><td>{m.unit}</td>
                <td><PagesFor doc={doc} sha={sha} parameter={m.parameter} value={m.value} /></td>
                <td><button className="btn small danger" onClick={() => setTruth({ ...truth, missing: missing.filter((_, j) => j !== i) })}>Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function ExpectedMatches({ truth, setTruth, doc, canonicals }) {
  const [query, setQuery] = useState("");
  const labels = useMemo(() => {
    const byLabel = {};
    for (const s of doc.samples || []) {
      for (const d of s.diagnostic) {
        const label = d.extracted_parameter;
        if (!label || String(label).startsWith("__")) continue;
        byLabel[label] = byLabel[label] || new Set();
        byLabel[label].add(scoredCanonical(d));
      }
    }
    return Object.entries(byLabel).map(([label, set]) => ({ label, actual: [...set] }))
      .sort((a, b) => (b.actual.some(Boolean) - a.actual.some(Boolean)) || a.label.localeCompare(b.label));
  }, [doc]);
  const matching = truth.matching || {};
  const setExpected = (label, value) => {
    const next = { ...matching };
    if (value === undefined) delete next[label];
    else next[label] = value;
    setTruth({ ...truth, matching: next });
  };
  const shown = labels.filter((l) => !query || l.label.toLowerCase().includes(query.toLowerCase()));

  return (
    <div className="card">
      <Explain>
        Which canonical parameter each lab label <em>should</em> score as. Only labels you set are graded.
        Choose "should not score" for labels that must stay unmatched (for example a BW value that
        uses a different method).
      </Explain>
      <input placeholder="Filter labels…" value={query} onChange={(e) => setQuery(e.target.value)} style={{ width: 260, marginBottom: 8 }} />
      <datalist id="gt-canonicals">{canonicals.map((c) => <option key={c} value={c} />)}</datalist>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Lab label</th><th>Matched to now</th><th>Expected</th><th /></tr></thead>
          <tbody>
            {shown.map(({ label, actual }) => {
              const has = Object.prototype.hasOwnProperty.call(matching, label);
              const expected = matching[label];
              const ok = has && actual.length === 1 && actual[0] === expected;
              return (
                <tr key={label}>
                  <td>{label}</td>
                  <td>{actual.map((a, i) => <div key={i}>{a ? a : <span className="muted">not scored</span>}</div>)}</td>
                  <td>
                    {has ? (
                      <span className="row">
                        <input list="gt-canonicals" value={expected ?? ""} placeholder="should not score" style={{ width: 260 }}
                               onChange={(e) => setExpected(label, e.target.value || null)} />
                        {ok ? <Badge tone="ok">matches</Badge> : <Badge tone="bad">differs</Badge>}
                      </span>
                    ) : <span className="muted small">not set</span>}
                  </td>
                  <td style={{ whiteSpace: "nowrap" }}>
                    {!has && <button className="btn small" onClick={() => setExpected(label, actual[0] ?? null)}>Confirm current</button>}{" "}
                    {!has && <button className="btn small" onClick={() => setExpected(label, "")}>Set…</button>}
                    {has && <button className="btn small" onClick={() => setExpected(label, undefined)}>Clear</button>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
